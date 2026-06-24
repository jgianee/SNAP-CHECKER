import os
import io
import cv2
import numpy as np
from flask import Flask, request, jsonify
from flask_cors import CORS
from PIL import Image
import pytesseract
import base64
import json
import fitz
import re
import csv
from difflib import SequenceMatcher
from werkzeug.exceptions import BadRequest

app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}})

MASTERLISTS_FILE = os.path.join(os.path.dirname(__file__), 'masterlists.json')

@app.route('/')
def health_check():
    return jsonify({
        'status': 'healthy',
        'message': 'TestChecker API is running',
        'endpoints': ['/api/check', '/api/masterlist/upload']
    })

@app.route('/api/health')
def api_health():
    return jsonify({'status': 'ok', 'service': 'TestChecker API'})


def normalize_section_key(section):
    if not section:
        return ''
    return re.sub(r'[^A-Z0-9\-/]', '', str(section).upper())


def normalize_name_key(name):
    if not name:
        return ''
    cleaned = re.sub(r'[^A-Za-z\s\-\.]', ' ', str(name))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip().upper()
    return cleaned


def name_consonant_key(name):
    key = normalize_name_key(name)
    return ''.join(ch for ch in key if ch.isalpha() and ch not in 'AEIOU')


def name_tokens(name):
    cleaned = normalize_name_key(name)
    if not cleaned:
        return []
    return [token for token in cleaned.split(' ') if token]


def token_overlap_score(left_tokens, right_tokens):
    if not left_tokens or not right_tokens:
        return 0.0

    left_set = set(left_tokens)
    right_set = set(right_tokens)
    shared = left_set & right_set
    union = left_set | right_set
    return len(shared) / max(1, len(union))


def resolve_section_key(section_key, available_sections):
    if not section_key or not available_sections:
        return None

    if section_key in available_sections:
        return section_key

    # Tolerate transposed characters (e.g., TI-4206 vs IT-4206) and close OCR variants.
    best = None
    best_ratio = 0.0
    for candidate in available_sections:
        ratio = SequenceMatcher(None, section_key, candidate).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = candidate

    if best and best_ratio >= 0.62:
        return best

    return None


def load_masterlists():
    if not os.path.exists(MASTERLISTS_FILE):
        return {}

    try:
        with open(MASTERLISTS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {
                section: normalize_masterlist_students(students)
                for section, students in data.items()
            }
    except Exception as exc:
        app.logger.warning(f"Failed to load masterlists file: {exc}")

    return {}


def save_masterlists(masterlists):
    normalized = {
        section: normalize_masterlist_students(students)
        for section, students in masterlists.items()
    }
    with open(MASTERLISTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(normalized, f, ensure_ascii=True, indent=2)


def normalize_masterlist_students(students):
    if not isinstance(students, list):
        return []

    normalized_students = []
    seen = set()

    for student in students:
        if isinstance(student, dict):
            name = str(student.get('name', '')).strip()
            student_id = str(student.get('id', '')).strip()
        else:
            name = str(student).strip()
            student_id = ''

        if not name:
            continue

        dedupe_key = normalize_name_key(name)
        if student_id:
            dedupe_key = f"{dedupe_key}|{student_id.upper()}"

        if not dedupe_key or dedupe_key in seen:
            continue

        seen.add(dedupe_key)
        entry = {'name': name}
        if student_id:
            entry['id'] = student_id
        normalized_students.append(entry)

    return normalized_students


def parse_masterlist_file(file_storage):
    content = file_storage.read().decode('utf-8-sig', errors='ignore')
    reader = csv.reader(io.StringIO(content))

    rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not rows:
        return []

    header = [str(col).strip().lower() for col in rows[0]]
    name_col_idx = None
    id_col_idx = None
    for idx, col_name in enumerate(header):
        if col_name in ('name', 'student', 'student name', 'fullname', 'full name'):
            name_col_idx = idx
        elif col_name in ('id', 'student id', 'studentid', 'code', 'student code', 'number', 'student number'):
            id_col_idx = idx

    start_idx = 1 if name_col_idx is not None or id_col_idx is not None else 0
    if name_col_idx is None:
        name_col_idx = 0

    students = []
    seen = set()
    for row in rows[start_idx:]:
        raw_name = ''
        raw_id = ''
        
        if name_col_idx >= 0 and name_col_idx < len(row):
            raw_name = str(row[name_col_idx]).strip()
        if id_col_idx is not None and id_col_idx >= 0 and id_col_idx < len(row):
            raw_id = str(row[id_col_idx]).strip()
        
        if not raw_name:
            continue
        
        name_key = normalize_name_key(raw_name)
        if not name_key or name_key in seen:
            continue
        seen.add(name_key)
        
        student_entry = {'name': raw_name}
        if raw_id:
            student_entry['id'] = raw_id
        students.append(student_entry)

    return students


def find_student_by_id(student_id, section=None):
    """Look up a student by their ID in the masterlist."""
    if not student_id:
        return None, None, None

    student_id_normalized = str(student_id).strip().upper()
    masterlists = load_masterlists()

    sections_to_search = [section] if section else list(masterlists.keys())

    for sec in sections_to_search:
        if sec not in masterlists:
            continue
        students = normalize_masterlist_students(masterlists[sec])
        for student in students:
            if str(student.get('id', '')).strip().upper() == student_id_normalized:
                return student.get('name'), sec, student.get('id')

    return None, None, None


def detect_student_id_from_bubbles(img, bubble_coords):
    """Detect student ID by reading shaded bubbles.
    
    bubble_coords: list of [x, y, r, positionKey, indexWithinPosition]
    positionKey: 0=M/F, 1=digit1, 2=digit2, 3=digit3
    indexWithinPosition: 0-1 for M/F, 0-9 for digits
    
    Returns: reconstructed ID string (e.g., "M10")
    """
    if not bubble_coords or len(bubble_coords) == 0:
        return ''
    
    if len(img.shape) == 3:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        gray = img
    
    # Use same preprocessing as bubble detection
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray)
    bg = cv2.GaussianBlur(clahe, (0, 0), 11)
    dark_map = cv2.subtract(bg, clahe)
    dark_map = cv2.normalize(dark_map, None, 0, 255, cv2.NORM_MINMAX)
    
    binary_marks = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 9
    )
    binary_marks = cv2.morphologyEx(binary_marks, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8), iterations=1)
    
    # Detection thresholds
    threshold_floor = 8.0
    std_factor = 0.65
    max_ratio_floor = 0.62
    recovery_min = 11.0
    recovery_gap = 3.5
    
    # Group bubbles by position and within-position index
    positions = {}
    for x, y, r, pos_key, idx_within_pos in bubble_coords:
        if pos_key not in positions:
            positions[pos_key] = []
        positions[pos_key].append((x, y, r, idx_within_pos))
    
    detected_id = ''
    position_keys = sorted(positions.keys())
    detection_details = {}
    
    # Mapping for position 0 (gender/letter)
    gender_map = {0: 'M', 1: 'F'}
    
    for pos in position_keys:
        bubbles_in_pos = positions[pos]
        scores = []
        
        # Score each bubble in this position
        for x, y, r, idx_within_pos in bubbles_in_pos:
            inner_r = max(2, int(round(r * 0.62)))
            ring_outer_r = max(inner_r + 2, int(round(r * 1.25)))
            
            inner_mask = np.zeros(dark_map.shape, dtype=np.uint8)
            ring_mask = np.zeros(dark_map.shape, dtype=np.uint8)
            
            cv2.circle(inner_mask, (int(x), int(y)), inner_r, 255, -1)
            cv2.circle(ring_mask, (int(x), int(y)), ring_outer_r, 255, -1)
            cv2.circle(ring_mask, (int(x), int(y)), int(r), 0, -1)
            
            inner_dark = float(cv2.mean(dark_map, mask=inner_mask)[0])
            ring_dark = float(cv2.mean(dark_map, mask=ring_mask)[0])
            inner_area = max(1, cv2.countNonZero(inner_mask))
            binary_fill_ratio = cv2.countNonZero(cv2.bitwise_and(binary_marks, binary_marks, mask=inner_mask)) / inner_area
            
            score = (inner_dark - (0.45 * ring_dark)) + (85.0 * binary_fill_ratio)
            scores.append((idx_within_pos, score))
        
        score_values = np.array([score for _, score in scores], dtype=np.float32)
        mean_score = float(score_values.mean())
        std_score = float(score_values.std())
        max_score = float(score_values.max())
        
        adaptive_threshold = max(threshold_floor, mean_score + (std_factor * std_score))
        filled_indices = [idx for idx, score in scores if score >= adaptive_threshold and score >= (max_ratio_floor * max_score)]
        
        # Recovery for faint fills
        if len(filled_indices) == 0 and len(scores) >= 2:
            sorted_scores = sorted(scores, key=lambda item: item[1], reverse=True)
            best_idx, best_score = sorted_scores[0]
            second_score = sorted_scores[1][1]
            if best_score >= recovery_min and (best_score - second_score) >= recovery_gap:
                filled_indices = [best_idx]
        
        # Keep the darkest bubble if multiple are filled
        if len(filled_indices) > 1:
            selected_scores = sorted(
                [(idx, score) for idx, score in scores if idx in filled_indices],
                key=lambda item: item[1], reverse=True
            )
            if len(selected_scores) >= 2 and (selected_scores[0][1] - selected_scores[1][1]) >= (recovery_gap + 2.0):
                filled_indices = [selected_scores[0][0]]
        
        # Add detected character to ID
        # record detailed info for this position
        pos_scores = [{'index': int(idx), 'score': float(score)} for idx, score in scores]
        selected_idx = None
        selected_score = None
        if len(filled_indices) == 1:
            selected_idx = int(filled_indices[0])
            selected_score = float([s for i, s in scores if i == selected_idx][0])
        elif len(filled_indices) > 1:
            selected_idx = int(sorted([(i, s) for i, s in scores if i in filled_indices], key=lambda t: t[1], reverse=True)[0][0])
            selected_score = float(sorted([(i, s) for i, s in scores if i in filled_indices], key=lambda t: t[1], reverse=True)[0][1])

        detection_details[int(pos)] = {
            'scores': pos_scores,
            'adaptive_threshold': float(adaptive_threshold),
            'max_score': float(max_score),
            'selected_index': selected_idx,
            'selected_score': selected_score,
            'filled_indices': [int(x) for x in filled_indices]
        }

        if selected_idx is not None:
            if pos == 0:  # Position 0 is gender (M/F)
                detected_id += gender_map.get(selected_idx, str(selected_idx))
            else:  # Positions 1, 2, 3 are digits
                detected_id += str(selected_idx)
    # Normalize ID format: convert 'M10' or 'F9' -> 'M-10' or 'F-9' to match masterlist format
    if detected_id and re.match(r'^[MF]\d+$', detected_id):
        detected_id = f"{detected_id[0]}-{detected_id[1:]}"

    return detected_id, detection_details


def autocorrect_name_from_masterlist(ocr_name, ocr_section, expected_section=None):
    masterlists = load_masterlists()
    if not masterlists:
        return ocr_name, False, None, 0.0, 'no_masterlist'

    name_key = normalize_name_key(ocr_name)
    if not name_key:
        return ocr_name, False, None, 0.0, 'empty_ocr_name'

    available_sections = list(masterlists.keys())
    target_section = resolve_section_key(normalize_section_key(ocr_section), available_sections)
    preferred_section = resolve_section_key(normalize_section_key(expected_section), available_sections)

    candidate_groups = []
    roster_locked = False
    section_source = 'all_sections'
    if preferred_section and preferred_section in masterlists:
        candidate_groups = [(preferred_section, masterlists[preferred_section])]
        roster_locked = True
        section_source = 'expected_section'
    elif target_section and target_section in masterlists:
        candidate_groups = [(target_section, masterlists[target_section])]
        roster_locked = True
        section_source = 'ocr_section'
    elif len(masterlists) == 1:
        only_section = available_sections[0]
        candidate_groups = [(only_section, masterlists[only_section])]
        roster_locked = True
        section_source = 'single_masterlist'
    else:
        candidate_groups = list(masterlists.items())

    best_name = ocr_name
    best_section = None
    best_score = 0.0
    second_best_score = 0.0
    best_token_score = 0.0
    best_first_token = ''
    best_last_token = ''
    best_exact_token_hits = 0
    best_fuzzy_token_hits = 0

    ocr_tokens = name_tokens(ocr_name)
    ocr_compact = ''.join(ocr_tokens)
    ocr_consonants = name_consonant_key(ocr_name)
    ocr_first = ocr_tokens[0] if ocr_tokens else ''
    ocr_last = ocr_tokens[-1] if ocr_tokens else ''

    for section_key, names in candidate_groups:
        for name_entry in names:
            # Handle both old-style plain names and new-style student objects
            if isinstance(name_entry, dict):
                name = name_entry.get('name', '')
            else:
                name = str(name_entry)
            
            if not name:
                continue
            
            candidate_key = normalize_name_key(name)
            if not candidate_key:
                continue
            candidate_tokens = name_tokens(name)
            candidate_compact = ''.join(candidate_tokens)
            candidate_consonants = name_consonant_key(name)

            ratio = SequenceMatcher(None, name_key, candidate_key).ratio()
            compact_ratio = SequenceMatcher(None, ocr_compact, candidate_compact).ratio()
            token_overlap = token_overlap_score(ocr_tokens, candidate_tokens)

            consonant_ratio = 0.0
            if ocr_consonants and candidate_consonants:
                consonant_ratio = SequenceMatcher(None, ocr_consonants, candidate_consonants).ratio()

            first_ratio = 0.0
            last_ratio = 0.0
            if ocr_first and candidate_tokens:
                first_ratio = SequenceMatcher(None, ocr_first, candidate_tokens[0]).ratio()
            if ocr_last and candidate_tokens:
                last_ratio = SequenceMatcher(None, ocr_last, candidate_tokens[-1]).ratio()

            exact_token_hits = len(set(ocr_tokens) & set(candidate_tokens))

            fuzzy_token_hits = 0
            if ocr_tokens and candidate_tokens:
                for ocr_token in ocr_tokens:
                    best_token_ratio = max(
                        SequenceMatcher(None, ocr_token, candidate_token).ratio()
                        for candidate_token in candidate_tokens
                    )
                    if best_token_ratio >= 0.66:
                        fuzzy_token_hits += 1

            ratio = max(
                ratio,
                (0.40 * compact_ratio) + (0.35 * token_overlap) + (0.15 * first_ratio) + (0.10 * last_ratio),
                (0.45 * consonant_ratio) + (0.35 * token_overlap) + (0.10 * first_ratio) + (0.10 * last_ratio)
            )

            if ratio > best_score:
                second_best_score = best_score
                best_score = ratio
                best_name = name
                best_section = section_key
                best_token_score = token_overlap
                best_first_token = candidate_tokens[0] if candidate_tokens else ''
                best_last_token = candidate_tokens[-1] if candidate_tokens else ''
                best_exact_token_hits = exact_token_hits
                best_fuzzy_token_hits = fuzzy_token_hits
            elif ratio > second_best_score:
                second_best_score = ratio

    score_gap = best_score - second_best_score

    # Only autocorrect when the roster entry shares actual token evidence with the OCR text.
    strong_token_support = (
        best_token_score >= 0.34
        or best_exact_token_hits >= 1
        or best_fuzzy_token_hits >= 2
        or (ocr_first and best_first_token and ocr_first[0] == best_first_token[0])
        or (ocr_last and best_last_token and ocr_last[0] == best_last_token[0])
    )

    if best_score >= 0.82 and strong_token_support:
        return best_name, True, best_section, round(best_score, 3), 'high_confidence_match'

    if best_score >= 0.70 and score_gap >= 0.16 and strong_token_support:
        return best_name, True, best_section, round(best_score, 3), 'gap_supported_match'

    # If the teacher scoped a section, allow a medium-confidence correction when there
    # is clear separation from the next candidate. This helps faint pencil handwriting.
    if roster_locked and best_score >= 0.58 and score_gap >= 0.05:
        return best_name, True, best_section, round(best_score, 3), f'roster_mid_confidence:{section_source}'

    if roster_locked and best_score >= 0.50 and (best_fuzzy_token_hits >= 1 or best_exact_token_hits >= 1):
        return best_name, True, best_section, round(best_score, 3), f'roster_fuzzy_token_match:{section_source}'

    if roster_locked and best_score >= 0.44 and (best_fuzzy_token_hits >= 1 or len(ocr_tokens) <= 3):
        return best_name, True, best_section, round(best_score, 3), f'roster_low_confidence_locked:{section_source}'

    if (not roster_locked) and best_score >= 0.62 and score_gap >= 0.10 and strong_token_support:
        return best_name, True, best_section, round(best_score, 3), 'cross_section_confident'

    # Last-resort fallback for very noisy pencil OCR: pick clearly best roster candidate
    # only when it is sufficiently separated from the second-best candidate.
    if (not roster_locked) and best_score >= 0.35 and score_gap >= 0.09 and (best_fuzzy_token_hits >= 1 or best_exact_token_hits >= 1):
        return best_name, True, best_section, round(best_score, 3), 'cross_section_best_effort'

    # Deterministic classroom mode: if teacher selected a section and that section exists,
    # return the top candidate from that roster even with very noisy OCR. Mark for review.
    if preferred_section and preferred_section in masterlists and best_section == preferred_section and best_score >= 0.18:
        return best_name, True, best_section, round(best_score, 3), 'forced_expected_section_review'

    return ocr_name, False, None, round(best_score, 3), 'below_threshold'


@app.route('/api/masterlist/upload', methods=['POST'])
def upload_masterlist():
    if 'file' not in request.files:
        return jsonify({'error': "Missing required field 'file'"}), 400

    section = normalize_section_key(request.form.get('section', ''))
    if not section:
        return jsonify({'error': "Missing required field 'section'"}), 400

    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No file selected'}), 400

    try:
        students = parse_masterlist_file(file)
    except Exception as exc:
        app.logger.warning(f"/api/masterlist/upload: failed to parse CSV - {exc}")
        return jsonify({'error': 'Failed to parse masterlist file'}), 400

    if not students:
        return jsonify({'error': 'No valid student names found in file'}), 400

    masterlists = load_masterlists()
    masterlists[section] = students
    save_masterlists(masterlists)

    has_ids = any('id' in s for s in students if isinstance(s, dict))
    return jsonify({
        'section': section,
        'student_count': len(students),
        'has_student_ids': has_ids,
        'message': 'Masterlist uploaded successfully'
    })


@app.route('/api/masterlist', methods=['GET'])
def list_masterlists():
    masterlists = load_masterlists()
    summary = []
    for section, students in masterlists.items():
        has_ids = any(isinstance(student, dict) and 'id' in student for student in students)
        summary.append({
            'section': section,
            'student_count': len(students),
            'has_student_ids': has_ids
        })
    return jsonify({'masterlists': summary})

def image_to_base64(img):
    _, buffer = cv2.imencode('.png', img)
    return 'data:image/png;base64,' + base64.b64encode(buffer).decode('utf-8')

def pdf_to_image(pdf_bytes, page_number=0):
    """Convert PDF page to OpenCV image format"""
    try:
        pdf_document = fitz.open(stream=pdf_bytes, filetype="pdf")

        page = pdf_document[page_number]

        mat = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))

        pil_image = Image.frombytes("RGB", (mat.width, mat.height), mat.samples)

        opencv_image = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)

        pdf_document.close()
        
        return opencv_image
    except Exception as e:
        print(f"Error converting PDF to image: {e}")
        return None

def detect_black_border(img):
    """Detect the black border rectangle and return its coordinates and dimensions"""
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        def best_rect_from_contours(contours, img_shape):
            img_h, img_w = img_shape[:2]
            img_area = float(img_h * img_w)
            target_ratio = 595.0 / 842.0
            best_score = -1.0
            best_rect = None

            for contour in contours:
                x, y, w, h = cv2.boundingRect(contour)
                if w <= 0 or h <= 0:
                    continue

                area_ratio = (w * h) / img_area
                if area_ratio < 0.12:
                    continue

                ratio = w / float(h)
                ratio_penalty = abs(ratio - target_ratio)
                if ratio_penalty > 0.35:
                    continue

                score = area_ratio - ratio_penalty
                if score > best_score:
                    best_score = score
                    best_rect = (x, y, w, h)

            return best_rect

        blur = cv2.GaussianBlur(gray, (5, 5), 0)

        # Pass 1: adaptive threshold + close gaps.
        thresh = cv2.adaptiveThreshold(
            blur,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            31,
            8
        )
        kernel = np.ones((5, 5), np.uint8)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=1)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rect = best_rect_from_contours(contours, img.shape)
        if rect is not None:
            return rect

        # Pass 2: edge-based contour extraction for low-contrast scans.
        edges = cv2.Canny(blur, 50, 150)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rect = best_rect_from_contours(contours, img.shape)
        if rect is not None:
            return rect

        return None
    except Exception as e:
        print(f"Error detecting black border: {e}")
        return None

def _clip_roi(img, x, y, w, h):
    img_h, img_w = img.shape[:2]
    x1 = max(0, int(x))
    y1 = max(0, int(y))
    x2 = min(img_w, int(x + w))
    y2 = min(img_h, int(y + h))
    if x2 <= x1 or y2 <= y1:
        return None
    return img[y1:y2, x1:x2]


def _expand_box(img, x, y, w, h, pad_left=0, pad_top=0, pad_right=0, pad_bottom=0):
    img_h, img_w = img.shape[:2]
    x1 = max(0, int(x - pad_left))
    y1 = max(0, int(y - pad_top))
    x2 = min(img_w, int(x + w + pad_right))
    y2 = min(img_h, int(y + h + pad_bottom))
    if x2 <= x1 or y2 <= y1:
        return None
    return img[y1:y2, x1:x2]


def _ocr_variants(roi):
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    upscaled = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    denoised = cv2.bilateralFilter(upscaled, 7, 50, 50)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(denoised)

    # Pencil handwriting is often low contrast; normalize background illumination.
    blurred_bg = cv2.GaussianBlur(clahe, (0, 0), 6)
    normalized = cv2.divide(clahe, blurred_bg, scale=255)

    sharpen_kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
    sharpened = cv2.filter2D(normalized, -1, sharpen_kernel)

    _, otsu = cv2.threshold(sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    adaptive = cv2.adaptiveThreshold(
        sharpened,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        12
    )
    inverted = cv2.bitwise_not(otsu)

    return [clahe, normalized, sharpened, otsu, inverted, adaptive]


def _text_score(text, regex_pattern):
    if not text:
        return -1.0

    normalized = ' '.join(text.split()).strip()
    if not normalized:
        return -1.0

    matched_chars = ''.join(re.findall(regex_pattern, normalized))
    ratio = len(matched_chars) / max(1, len(normalized))

    # Reward valid character ratio and useful length, penalize noisy punctuation.
    noise_penalty = normalized.count('|') + normalized.count('[') + normalized.count(']')
    return (ratio * 10.0) + min(len(matched_chars), 40) - (1.5 * noise_penalty)


def _best_text_candidate(candidates, regex_pattern):
    best = ''
    best_score = -1.0

    for text in candidates:
        if not text:
            continue
        score = _text_score(text, regex_pattern)
        if score > best_score:
            best_score = score
            best = text

    return best


def ocr_region(img, x, y, w, h, configs, regex_pattern):
    roi = _clip_roi(img, x, y, w, h)
    if roi is None:
        return ''

    best_text = ''
    best_score = -1.0

    for variant in _ocr_variants(roi):
        pil_img = Image.fromarray(variant)
        for config in configs:
            raw_text = pytesseract.image_to_string(pil_img, config=config).strip()

            # Confidence-aware text extraction gives better stability on pencil writing.
            data = pytesseract.image_to_data(
                pil_img,
                config=config,
                output_type=pytesseract.Output.DICT
            )
            words = []
            confidences = []
            for word, conf in zip(data.get('text', []), data.get('conf', [])):
                token = (word or '').strip()
                if not token:
                    continue
                words.append(token)
                try:
                    conf_value = float(conf)
                    if conf_value >= 0:
                        confidences.append(conf_value)
                except (TypeError, ValueError):
                    pass

            data_text = ' '.join(words).strip()
            candidate_text = data_text if data_text else raw_text

            confidence_bonus = (sum(confidences) / len(confidences)) / 15.0 if confidences else 0.0
            score = _text_score(candidate_text, regex_pattern) + confidence_bonus
            if score > best_score:
                best_score = score
                best_text = candidate_text

    return best_text


def ocr_field(img, box, configs, regex_pattern, paddings):
    best_text = ''
    best_score = -1.0

    for pad_left, pad_top, pad_right, pad_bottom in paddings:
        roi = _expand_box(img, *box, pad_left=pad_left, pad_top=pad_top, pad_right=pad_right, pad_bottom=pad_bottom)
        if roi is None:
            continue

        for variant in _ocr_variants(roi):
            pil_img = Image.fromarray(variant)
            for config in configs:
                raw_text = pytesseract.image_to_string(pil_img, config=config).strip()

                data = pytesseract.image_to_data(
                    pil_img,
                    config=config,
                    output_type=pytesseract.Output.DICT
                )
                words = []
                confidences = []
                for word, conf in zip(data.get('text', []), data.get('conf', [])):
                    token = (word or '').strip()
                    if not token:
                        continue
                    words.append(token)
                    try:
                        conf_value = float(conf)
                        if conf_value >= 0:
                            confidences.append(conf_value)
                    except (TypeError, ValueError):
                        pass

                data_text = ' '.join(words).strip()
                candidate_text = data_text if data_text else raw_text

                confidence_bonus = (sum(confidences) / len(confidences)) / 15.0 if confidences else 0.0
                box_bonus = 0.0
                if pad_left or pad_top or pad_right or pad_bottom:
                    box_bonus = 0.25

                score = _text_score(candidate_text, regex_pattern) + confidence_bonus + box_bonus
                if score > best_score:
                    best_score = score
                    best_text = candidate_text

    return best_text

def clean_ocr_text(text, label_hints):
    if not text:
        return ''

    cleaned = ' '.join(text.split()).strip()
    upper = cleaned.upper()

    for label in label_hints:
        idx = upper.find(label)
        if idx != -1:
            cleaned = cleaned[idx + len(label):].strip(" :.-_|[]{}")
            upper = cleaned.upper()
            break

    return cleaned.strip(" :.-_|[]{}")


def normalize_name(name):
    if not name:
        return ''

    cleaned = re.sub(r'[^A-Za-z\s\-\.]', ' ', name)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' .-')

    # Keep original case if mixed-case is already meaningful; otherwise title-case.
    if cleaned.isupper() or cleaned.islower():
        cleaned = ' '.join(part.capitalize() for part in cleaned.split())

    return cleaned


def normalize_section(section):
    if not section:
        return ''

    cleaned = section.upper().replace(' ', '')
    cleaned = re.sub(r'[^A-Z0-9\-/]', '', cleaned)

    chars = list(cleaned)
    for i, ch in enumerate(chars):
        prev_is_digit = i > 0 and chars[i - 1].isdigit()
        next_is_digit = i < len(chars) - 1 and chars[i + 1].isdigit()
        if prev_is_digit or next_is_digit:
            if ch == 'O':
                chars[i] = '0'
            elif ch in ('I', 'L'):
                chars[i] = '1'
            elif ch == 'S':
                chars[i] = '5'
            elif ch == 'B':
                chars[i] = '8'

    cleaned = ''.join(chars)

    # If there is no separator but pattern is like ABC1234, format it as ABC-1234.
    if '-' not in cleaned and '/' not in cleaned:
        match = re.match(r'^([A-Z]+)(\d+)$', cleaned)
        if match:
            cleaned = f"{match.group(1)}-{match.group(2)}"

    return cleaned

def detect_bubbles(img, bubble_coords, sensitivity='pencil'):
    if len(img.shape) == 3:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        gray = img

    # Pencil marks are light, so boost local contrast and isolate dark strokes.
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray)
    bg = cv2.GaussianBlur(clahe, (0, 0), 11)
    dark_map = cv2.subtract(bg, clahe)
    dark_map = cv2.normalize(dark_map, None, 0, 255, cv2.NORM_MINMAX)

    # Create a binary mark map and use fill ratio so faint shading is still detectable.
    binary_marks = cv2.adaptiveThreshold(
        clahe,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        35,
        9
    )
    binary_marks = cv2.morphologyEx(binary_marks, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8), iterations=1)

    if sensitivity == 'strict':
        threshold_floor = 12.0
        std_factor = 0.85
        max_ratio_floor = 0.72
        recovery_min = 16.0
        recovery_gap = 5.0
    else:
        threshold_floor = 8.0
        std_factor = 0.65
        max_ratio_floor = 0.62
        recovery_min = 11.0
        recovery_gap = 3.5

    answers = []
    for item_bubbles in bubble_coords:
        scores = []

        for idx, (x, y, r) in enumerate(item_bubbles):
            inner_r = max(2, int(round(r * 0.62)))
            ring_outer_r = max(inner_r + 2, int(round(r * 1.25)))

            inner_mask = np.zeros(dark_map.shape, dtype=np.uint8)
            ring_mask = np.zeros(dark_map.shape, dtype=np.uint8)

            cv2.circle(inner_mask, (x, y), inner_r, 255, -1)
            cv2.circle(ring_mask, (x, y), ring_outer_r, 255, -1)
            cv2.circle(ring_mask, (x, y), r, 0, -1)

            inner_dark = float(cv2.mean(dark_map, mask=inner_mask)[0])
            ring_dark = float(cv2.mean(dark_map, mask=ring_mask)[0])
            inner_area = max(1, cv2.countNonZero(inner_mask))
            binary_fill_ratio = cv2.countNonZero(cv2.bitwise_and(binary_marks, binary_marks, mask=inner_mask)) / inner_area

            # Subtract nearby darkness so printed bubble outlines do not look filled.
            score = (inner_dark - (0.45 * ring_dark)) + (85.0 * binary_fill_ratio)
            scores.append((idx, score))

        score_values = np.array([score for _, score in scores], dtype=np.float32)
        mean_score = float(score_values.mean())
        std_score = float(score_values.std())
        max_score = float(score_values.max())

        adaptive_threshold = max(threshold_floor, mean_score + (std_factor * std_score))
        filled_bubbles = [idx for idx, score in scores if score >= adaptive_threshold and score >= (max_ratio_floor * max_score)]

        # Recovery for faint fills: accept one clear darkest bubble.
        if len(filled_bubbles) == 0 and len(scores) >= 2:
            sorted_scores = sorted(scores, key=lambda item: item[1], reverse=True)
            best_idx, best_score = sorted_scores[0]
            second_score = sorted_scores[1][1]
            if best_score >= recovery_min and (best_score - second_score) >= recovery_gap:
                filled_bubbles = [best_idx]

        # If multiple are above threshold but one is clearly darkest, keep single answer.
        if len(filled_bubbles) > 1:
            selected_scores = sorted(
                [(idx, score) for idx, score in scores if idx in filled_bubbles],
                key=lambda item: item[1],
                reverse=True
            )
            if len(selected_scores) >= 2 and (selected_scores[0][1] - selected_scores[1][1]) >= (recovery_gap + 2.0):
                filled_bubbles = [selected_scores[0][0]]

        if len(filled_bubbles) == 1:
            answers.append(filled_bubbles[0])
        elif len(filled_bubbles) > 1:
            answers.append('Multiple Answers')
        else:
            answers.append(None)

    return answers


def process_sheet_image(img, test_info, answer_key, num_items, num_choices, scan_sensitivity='pencil'):
    border_info = detect_black_border(img)
    used_border_fallback = False
    if border_info is None:
        # Fallback: continue with full image instead of failing hard.
        img_h, img_w = img.shape[:2]
        border_x, border_y, border_w, border_h = 0, 0, img_w, img_h
        used_border_fallback = True
        app.logger.warning('/api/check: black border not detected, using full image bounds')
    else:
        border_x, border_y, border_w, border_h = border_info

    cropped_img = img[border_y:border_y+border_h, border_x:border_x+border_w]

    img = cropped_img
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    ref_width = 595
    ref_height = 842

    scale_x = border_w / ref_width
    scale_y = border_h / ref_height

    grid_params = test_info.get('grid_layout_params', {})
    if grid_params:
        items_per_column = grid_params.get('itemsPerColumn', 25)
        col_width_pdf = grid_params.get('colWidth', (ref_width - 120) / 2)
        col_x_pdf = grid_params.get('colX', [60, 60 + (ref_width - 120) / 2])
        row_h_pdf = grid_params.get('rowH', 22)
        col_w_pdf = grid_params.get('colW', 20)
        bubble_r_pdf = grid_params.get('bubbleR', 7)
        number_width_pdf = grid_params.get('numberWidth', 18)
        gap_pdf = grid_params.get('gap', 8)
        group_offset_pdf = grid_params.get('groupOffset', (col_width_pdf - (number_width_pdf + gap_pdf + num_choices * col_w_pdf)) / 2)
        grid_start_y_pdf = grid_params.get('gridStartY', 0) + 3
        grid_start_y = int(grid_start_y_pdf * scale_y)
    else:
        items_per_column = 25
        col_width_pdf = (ref_width - 120) / 2
        col_x_pdf = [60, 60 + col_width_pdf]
        row_h_pdf = 22
        col_w_pdf = 20
        bubble_r_pdf = 7
        number_width_pdf = 18
        gap_pdf = 8
        group_offset_pdf = (col_width_pdf - (number_width_pdf + gap_pdf + num_choices * col_w_pdf)) / 2
        grid_start_y_pdf = int(test_info.get('grid_start_y', 120)) + 3
        grid_start_y = int(grid_start_y_pdf * scale_y)

    col_x = [int(x * scale_x) for x in col_x_pdf]
    col_width = col_width_pdf * scale_x
    row_h = int(row_h_pdf * scale_y)
    row_h = int(row_h * 1.04)
    col_w = int(col_w_pdf * scale_x)
    bubble_r = int(bubble_r_pdf * ((scale_x + scale_y) / 2))
    number_width = int(number_width_pdf * scale_x)
    gap = int(gap_pdf * scale_x)
    group_offset = int(group_offset_pdf * scale_x)

    name_box_pdf = (48, 114, 226, 28)
    section_box_pdf = (48, 142, 226, 28)
    # Value-only regions (exclude printed labels) improve handwriting OCR quality.
    name_value_box_pdf = (92, 114, 176, 28)
    section_value_box_pdf = (154, 142, 114, 28)
    name_box = tuple(int(v * (scale_x if i % 2 == 0 else scale_y)) for i, v in enumerate(name_box_pdf))
    section_box = tuple(int(v * (scale_x if i % 2 == 0 else scale_y)) for i, v in enumerate(section_box_pdf))
    name_value_box = tuple(int(v * (scale_x if i % 2 == 0 else scale_y)) for i, v in enumerate(name_value_box_pdf))
    section_value_box = tuple(int(v * (scale_x if i % 2 == 0 else scale_y)) for i, v in enumerate(section_value_box_pdf))

    name_configs = [
        '--psm 7 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .,-',
        '--psm 6 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .,-',
        '--psm 11 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .,-',
        '--psm 13 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz .,-'
    ]
    section_configs = [
        '--psm 7 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/- ',
        '--psm 6 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/- ',
        '--psm 11 --oem 1 -c preserve_interword_spaces=1 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/- '
    ]

    raw_name_value = ocr_field(
        img,
        name_value_box,
        configs=name_configs,
        regex_pattern=r'[A-Za-z .,-]',
        paddings=[(4, 2, 18, 8), (8, 3, 24, 10), (0, 2, 28, 10)]
    )

    raw_name_full = ocr_field(
        img,
        name_box,
        configs=name_configs,
        regex_pattern=r'[A-Za-z .,-]',
        paddings=[(6, 4, 28, 10), (10, 4, 36, 12), (0, 2, 42, 12)]
    )

    raw_section_value = ocr_field(
        img,
        section_value_box,
        configs=section_configs,
        regex_pattern=r'[A-Za-z0-9/\- ]',
        paddings=[(4, 1, 14, 6), (8, 2, 20, 8), (0, 0, 24, 8)]
    )

    raw_section_full = ocr_field(
        img,
        section_box,
        configs=section_configs,
        regex_pattern=r'[A-Za-z0-9/\- ]',
        paddings=[(6, 2, 20, 8), (10, 2, 30, 10), (0, 0, 34, 10)]
    )

    raw_name = _best_text_candidate([raw_name_value, raw_name_full], r'[A-Za-z .,-]')
    raw_section = _best_text_candidate([raw_section_value, raw_section_full], r'[A-Za-z0-9/\- ]')

    # Try to detect student ID from shaded bubbles if configured in test_info
    raw_student_id = ''
    student_id = ''
    student_id_bubbles_pdf = test_info.get('student_id_bubbles', None)
    if student_id_bubbles_pdf:
        # Scale bubble coordinates from PDF space to image space
        scaled_bubbles = []
        for spec in student_id_bubbles_pdf:
            # Support both 4-element (x,y,r,pos) and 5-element (x,y,r,pos,idx) specs
            try:
                x = spec[0]
                y = spec[1]
                r = spec[2]
                pos = spec[3]
                idx = spec[4] if len(spec) > 4 else 0
            except Exception:
                # Skip malformed entries
                continue

            scaled_x = int(x * scale_x)
            scaled_y = int(y * scale_y)
            scaled_r = int(r * scale_x)  # Use scale_x for radius
            # Ensure we pass position and indexWithinPosition to the detector
            scaled_bubbles.append((scaled_x, scaled_y, scaled_r, pos, int(idx)))
        
        # Detect shaded bubbles and reconstruct the ID (plus details)
        student_id, student_id_detection = detect_student_id_from_bubbles(img, scaled_bubbles)
        if student_id:
            student_id = student_id.strip().upper()
        else:
            student_id = ''

    # Extract gender and digit parts for clarity/debugging
    student_gender_ocr = None
    student_id_digits = None
    if 'student_id_detection' not in locals():
        student_id_detection = {}
    if student_id:
        m = re.match(r'^([MF])[-]?(\d+)$', student_id)
        if m:
            student_gender_ocr = m.group(1)
            student_id_digits = m.group(2)
        else:
            # Try to interpret leading letter as gender
            if len(student_id) > 0 and student_id[0] in ('M', 'F'):
                student_gender_ocr = student_id[0]
                student_id_digits = student_id[1:]
            else:
                # fallback: all digits
                if student_id.isdigit():
                    student_id_digits = student_id

    name = normalize_name(clean_ocr_text(raw_name, ['NAME']))
    section = normalize_section(clean_ocr_text(raw_section, ['COURSE/SECTION', 'COURSE SECTION', 'SECTION']))

    expected_section = normalize_section(test_info.get('expected_section', ''))

    # If student ID is detected, look it up in the masterlist
    student_id_matched = False
    student_id_match_reason = ''
    student_id_candidates_tried = []
    if student_id:
        # Try direct match first, then try common ID format variants
        candidates = [student_id]
        if '-' in student_id:
            candidates.append(student_id.replace('-', ''))
        else:
            # insert dash after gender letter if missing (e.g., M10 -> M-10)
            if len(student_id) > 1 and student_id[0] in ('M', 'F'):
                candidates.append(f"{student_id[0]}-{student_id[1:]}")

        # Deduplicate preserving order
        seen_cand = set()
        ordered_candidates = []
        for c in candidates:
            cu = c.upper()
            if cu not in seen_cand:
                seen_cand.add(cu)
                ordered_candidates.append(cu)

        matched_name = None
        matched_sec = None
        matched_id = None
        for cand in ordered_candidates:
            student_id_candidates_tried.append(cand)
            matched_name, matched_sec, matched_id = find_student_by_id(cand, expected_section)
            if matched_name:
                student_id = cand
                break

        if matched_name:
            final_name = matched_name
            final_section = matched_sec if matched_sec else (expected_section if expected_section else section)
            corrected_name = matched_name
            matched = True
            matched_section = matched_sec
            match_score = 1.0
            match_reason = f'student_id_match:{matched_id}'
            name_needs_review = False
            student_id_matched = True
            student_id_match_reason = 'id_found_and_matched'
        else:
            # Student ID was recognized but not found in the masterlist
            student_id_match_reason = 'id_recognized_not_found'
            # Fall back to name-based matching
            corrected_name, matched, matched_section, match_score, match_reason = autocorrect_name_from_masterlist(
                name,
                section,
                expected_section=expected_section
            )
            final_name = corrected_name if matched else name
            final_section = matched_section if matched and matched_section else (expected_section if expected_section else section)
            name_needs_review = str(match_reason).startswith('forced_expected_section_review')
    else:
        # No student ID detected, use name-based matching
        corrected_name, matched, matched_section, match_score, match_reason = autocorrect_name_from_masterlist(
            name,
            section,
            expected_section=expected_section
        )
        final_name = corrected_name if matched else name
        final_section = matched_section if matched and matched_section else (expected_section if expected_section else section)
        name_needs_review = str(match_reason).startswith('forced_expected_section_review')

    bubble_coords = []
    for i in range(num_items):
        col = 0 if i < items_per_column else 1
        idx_in_col = i if col == 0 else i - items_per_column
        x = col_x[col]
        y = grid_start_y + idx_in_col * row_h
        for_bubbles = []
        for c in range(num_choices):
            bubble_x = x + group_offset + number_width + gap + c * col_w
            bubble_y = y + bubble_r + 7
            for_bubbles.append((int(round(bubble_x)), int(round(bubble_y)), int(round(bubble_r))))
        bubble_coords.append(for_bubbles)

    answers_idx = detect_bubbles(gray, bubble_coords, sensitivity=scan_sensitivity)
    choice_labels = ['A', 'B', 'C', 'D', 'E', 'F'][:num_choices]
    answers = []
    for idx in answers_idx:
        if idx == 'Multiple Answers':
            answers.append('Multiple Answers')
        elif idx is not None:
            answers.append(choice_labels[idx])
        else:
            answers.append(None)

    score = 0
    item_results = []
    for i, (ans, correct) in enumerate(zip(answers, answer_key)):
        correct_bool = (ans == correct)
        if correct_bool:
            score += 1
        item_results.append({
            'number': i + 1,
            'answer': ans,
            'correct_answer': correct,
            'correct': correct_bool
        })

    annotated = img.copy()

    cv2.rectangle(annotated, (0, 0), (border_w, border_h), (255, 255, 0), 2)

    for i, item_bubbles in enumerate(bubble_coords):
        for c, (x, y, r) in enumerate(item_bubbles):
            color = (0, 255, 0) if answers_idx[i] == c and answers[i] == answer_key[i] else (0, 0, 255) if answers_idx[i] == c else (180, 180, 180)
            cv2.circle(annotated, (x, y), r, color, 2)

    cv2.rectangle(annotated, (name_box[0], name_box[1]), (name_box[0] + name_box[2], name_box[1] + name_box[3]), (255, 0, 0), 2)
    cv2.rectangle(annotated, (section_box[0], section_box[1]), (section_box[0] + section_box[2], section_box[1] + section_box[3]), (255, 0, 0), 2)

    annotated_b64 = image_to_base64(annotated)

    return {
        'name': final_name,
        'name_ocr': name,
        'section': final_section,
        'section_ocr': section,
        'score': score,
        'item_results': item_results,
        'name_autocorrected': matched,
        'name_needs_review': name_needs_review,
        'name_match_score': match_score,
        'name_match_reason': match_reason,
        'expected_section': expected_section,
        'matched_masterlist_section': matched_section,
        'scan_sensitivity': scan_sensitivity,
        'border_fallback_used': used_border_fallback,
        'annotated_image': annotated_b64,
        'student_id_ocr': student_id,
        'student_gender_ocr': student_gender_ocr,
        'student_id_digits': student_id_digits,
        'student_id_candidates_tried': student_id_candidates_tried,
        'student_id_detection': student_id_detection,
        'student_id_matched': student_id_matched,
        'student_id_match_reason': student_id_match_reason,
    }

@app.route('/api/check', methods=['POST'])
def check_sheet():
    try:
        if 'file' not in request.files:
            app.logger.warning("/api/check: missing file in multipart form data")
            return jsonify({'error': "Missing required field 'file'"}), 400

        raw_test_info = request.form.get('test_info')
        if raw_test_info is None:
            app.logger.warning("/api/check: missing test_info field")
            return jsonify({'error': "Missing required field 'test_info'"}), 400

        raw_answer_key = request.form.get('answer_key')
        if raw_answer_key is None:
            app.logger.warning("/api/check: missing answer_key field")
            return jsonify({'error': "Missing required field 'answer_key'"}), 400

        file = request.files['file']
        test_info = json.loads(raw_test_info)
        answer_key = json.loads(raw_answer_key)
    except json.JSONDecodeError as exc:
        app.logger.warning(f"/api/check: invalid JSON payload - {exc}")
        return jsonify({'error': 'Invalid JSON in test_info or answer_key'}), 400
    except BadRequest as exc:
        app.logger.warning(f"/api/check: bad request payload - {exc}")
        return jsonify({'error': 'Malformed multipart/form-data request'}), 400

    if not isinstance(test_info, dict):
        return jsonify({'error': 'test_info must be a JSON object'}), 400

    if not isinstance(answer_key, list):
        return jsonify({'error': 'answer_key must be a JSON array'}), 400

    try:
        num_items = int(test_info['num_items'])
        num_choices = int(test_info['num_choices'])
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': "test_info must include numeric 'num_items' and 'num_choices'"}), 400

    if num_items <= 0 or num_choices <= 0:
        return jsonify({'error': 'num_items and num_choices must be greater than 0'}), 400
    scan_sensitivity = str(test_info.get('scan_sensitivity', 'pencil')).lower().strip()
    if scan_sensitivity not in ('pencil', 'strict'):
        scan_sensitivity = 'pencil'

    filename = file.filename or ''
    file_content = file.read()

    if filename.lower().endswith('.pdf'):
        try:
            pdf_document = fitz.open(stream=file_content, filetype='pdf')
        except Exception as exc:
            app.logger.warning(f"/api/check: failed to open PDF - {exc}")
            return jsonify({'error': 'Failed to open PDF file'}), 400

        page_results = []
        total_pages = len(pdf_document)
        if total_pages == 0:
            pdf_document.close()
            return jsonify({'error': 'PDF has no pages'}), 400

        try:
            for page_number in range(total_pages):
                page = pdf_document[page_number]
                mat = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
                pil_image = Image.frombytes('RGB', (mat.width, mat.height), mat.samples)
                img = cv2.cvtColor(np.array(pil_image), cv2.COLOR_RGB2BGR)

                result = process_sheet_image(
                    img,
                    test_info,
                    answer_key,
                    num_items,
                    num_choices,
                    scan_sensitivity=scan_sensitivity,
                )
                result['file_name'] = f"{filename} - page {page_number + 1}"
                result['page_number'] = page_number + 1
                result['page_count'] = total_pages
                result['source_file_name'] = filename
                page_results.append(result)
        finally:
            pdf_document.close()

        return jsonify({
            'file_name': filename,
            'is_multi_page_pdf': True,
            'page_count': total_pages,
            'results': page_results,
        })

    in_memory = np.frombuffer(file_content, np.uint8)
    img = cv2.imdecode(in_memory, cv2.IMREAD_COLOR)

    if img is None:
        return jsonify({'error': 'Failed to decode image'}), 400

    result = process_sheet_image(
        img,
        test_info,
        answer_key,
        num_items,
        num_choices,
        scan_sensitivity=scan_sensitivity,
    )
    result['file_name'] = filename
    return jsonify(result)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False) 