from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

# Initialize the database instance
db = SQLAlchemy()

class AnswerSheetTemplate(db.Model):
    __tablename__ = 'answer_sheet_templates'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    exam_type = db.Column(db.String(100))
    subject_name = db.Column(db.String(255), nullable=False)
    academic_term = db.Column(db.String(100))
    test_directions = db.Column(db.Text)
    num_items = db.Column(db.Integer, nullable=False)
    num_choices = db.Column(db.Integer, nullable=False)
    
    # We store the ['A', 'C', 'B'] array as a JSON string
    answer_key_json = db.Column(db.JSON) 
    
    # THE SEVERANCE ENGINE: Instead of deleting, we flip this to False
    is_active = db.Column(db.Boolean, default=True) 
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Masterlist(db.Model):
    __tablename__ = 'masterlists'
    
    id = db.Column(db.Integer, primary_key=True)
    template_id = db.Column(db.Integer, db.ForeignKey('answer_sheet_templates.id'))
    section_name = db.Column(db.String(100), nullable=False)
    student_name = db.Column(db.String(255), nullable=False)
    student_id = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ScanResult(db.Model):
    __tablename__ = 'scan_results'
    
    id = db.Column(db.Integer, primary_key=True)
    template_id = db.Column(db.Integer, db.ForeignKey('answer_sheet_templates.id'))
    
    # Snapshotted Student Data
    raw_ocr_name = db.Column(db.String(255))
    matched_student_name = db.Column(db.String(255))
    raw_ocr_section = db.Column(db.String(100))
    detected_student_id = db.Column(db.String(50))
    
    # The Grade (Snapshotted so it survives if the template is edited)
    score = db.Column(db.Integer, nullable=False)
    total_items = db.Column(db.Integer, nullable=False)
    
    # The Physical File Path (Fixes the Base64 Memory Leak)
    annotated_image_url = db.Column(db.String(500), nullable=False) 
    
    needs_review = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)