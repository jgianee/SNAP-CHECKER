from flask import Flask
from flask_cors import CORS
from models.schema import db
from routes.scan_routes import scan_api
import os

app = Flask(__name__)
CORS(app)

# Database Configuration (Using SQLite for now)
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'snapcheck.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialize Database
db.init_app(app)

# Register the Blueprint routes
app.register_blueprint(scan_api)

# Create tables if they don't exist
with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True, port=5000)