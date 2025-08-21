from flask import Flask
from flask_sqlalchemy import SQLAlchemy
import pytz

db = SQLAlchemy()

def create_app():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///ncet.db'
    db.init_app(app)
    app.secret_key = 'ncet_secret'

    # Add enumerate to Jinja2 environment globals to fix 'enumerate' undefined error in templates
    app.jinja_env.globals.update(enumerate=enumerate)

    # Timezone for IST
    app.config['IST'] = pytz.timezone('Asia/Kolkata')

    with app.app_context():
        # Import parts of our application
        from . import views
        from . import auth

    return app
