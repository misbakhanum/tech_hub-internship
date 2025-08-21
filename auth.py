from flask import render_template, request, redirect, url_for, session, flash, Blueprint
from ncet import db
from ncet.models import User

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        role = request.form.get('role')
        if role == 'admin':
            name = request.form.get('admin_name')
            email = request.form.get('admin_email')
            password = request.form.get('admin_password')
            confirm_password = request.form.get('admin_confirm_password')
            phone = request.form.get('admin_phone')

            if not all([name, email, password, confirm_password, phone]):
                error = "Please fill all admin fields."
                return render_template('signup.html', error=error)

            if password != confirm_password:
                error = "Passwords do not match."
                return render_template('signup.html', error=error)

            existing_user = User.query.filter_by(email=email).first()
            if existing_user:
                error = "Email already registered."
                return render_template('signup.html', error=error)

            new_user = User(email=email, password=password, name=name, role='admin')
            db.session.add(new_user)
            db.session.commit()
            flash("Admin registered successfully. Please login.", "success")
            return redirect(url_for('auth.login'))

        elif role == 'user':
            email = request.form.get('user_email')
            password = request.form.get('user_password')
            confirm_password = request.form.get('user_confirm_password')
            name = request.form.get('user_name')
            department = request.form.get('user_department')
            section = request.form.get('user_section')
            usn = request.form.get('user_usn')
            year = request.form.get('user_year')

            if not all([email, password, confirm_password, name, department, section, usn, year]):
                error = "Please fill all user fields."
                return render_template('signup.html', error=error)

            if password != confirm_password:
                error = "Passwords do not match."
                return render_template('signup.html', error=error)

            existing_user = User.query.filter_by(email=email).first()
            if existing_user:
                error = "Email already registered."
                return render_template('signup.html', error=error)

            new_user = User(email=email, password=password, name=name, department=department, semester=year, role='user', usn=usn)
            db.session.add(new_user)
            db.session.commit()
            flash("User registered successfully. Please login.", "success")
            return redirect(url_for('auth.login'))

        else:
            error = "Invalid role selected."
            return render_template('signup.html', error=error)

    return render_template('signup.html')

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')

        user = User.query.filter_by(email=email, password=password).first()
        if user:
            session['user_id'] = user.id
            session['role'] = user.role
            session['email'] = user.email
            if user.role == 'admin':
                return redirect(url_for('views.admin_dashboard'))
            else:
                return redirect(url_for('views.user_dashboard'))
        else:
            flash('Invalid email or password', 'danger')
            return render_template('login.html')

    return render_template('login.html')

@auth_bp.route('/logout')
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for('auth.login'))
