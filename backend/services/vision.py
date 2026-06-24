import cv2
import numpy as np
import fitz  # PyMuPDF
from PIL import Image
import json

# ---------------------------------------------------------
# PASTE YOUR OPENCV FUNCTIONS HERE:
# Paste: detect_black_border()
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
    
# Paste: detect_bubbles()
def detect_bubbles(img, bubble_coords, sensitivity='pencil'):
    if len(img.shape) == 3:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    else:
        gray = img
        
# Paste: detect_student_id_from_bubbles()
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

# Paste: process_sheet_image()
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
# ---------------------------------------------------------

def process_upload(file_bytes, answer_key_json, test_info_json):
    """
    Takes raw web bytes, runs your existing math, and returns the data.
    """
    # Convert web bytes to OpenCV image
    nparr = np.frombuffer(file_bytes, np.uint8)
    image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    
    if image is None:
        raise ValueError("Could not decode image.")

    answer_key = json.loads(answer_key_json)
    test_info = json.loads(test_info_json)

    # Call your massive existing function
    # Note: Ensure the arguments match what process_sheet_image expects
    result_data = process_sheet_image(
        image=image, 
        answer_key=answer_key, 
        test_info=test_info
    )
    
    return result_data