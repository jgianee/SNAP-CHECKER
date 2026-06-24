from flask import Blueprint, request, jsonify
from services.vision import process_upload
from models.schema import db, ScanResult
import os
import uuid
import cv2

scan_api = Blueprint('scan_api', __name__)

# Ensure the upload directory exists
os.makedirs("static/results", exist_ok=True)

@scan_api.route('/api/check', methods=['POST'])
def check_paper():
    try:
        file = request.files.get('file')
        answer_key = request.form.get('answer_key')
        test_info = request.form.get('test_info')

        if not file or not answer_key:
            return jsonify({"error": "Missing file or answer key"}), 400

        file_bytes = file.read()
        
        # 1. Run the Math
        result = process_upload(file_bytes, answer_key, test_info)
        
        # 2. Save the Physical Image (Fixes the memory leak!)
        filename = f"{uuid.uuid4().hex}.jpg"
        filepath = os.path.join("static", "results", filename)
        
        # Assuming process_sheet_image returns an 'annotated_image' in BGR format
        cv2.imwrite(filepath, result['annotated_image'])
        
        # 3. Log the historical record to the Database
        new_scan = ScanResult(
            score=result.get('score', 0),
            total_items=result.get('total_items', 0),
            raw_ocr_name=result.get('name', 'Unknown'),
            raw_ocr_section=result.get('section', 'Unknown'),
            annotated_image_url=f"/static/results/{filename}"
        )
        db.session.add(new_scan)
        db.session.commit()
        
        # 4. Return lightweight JSON to React
        return jsonify({
            "id": new_scan.id,
            "score": new_scan.score,
            "name": new_scan.raw_ocr_name,
            "section": new_scan.raw_ocr_section,
            "image_url": new_scan.annotated_image_url
        }), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500