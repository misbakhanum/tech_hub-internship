
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort
from datetime import datetime
import pytz
import os
import json
import subprocess
import tempfile
from sqlalchemy import inspect, text

from ncet.models import db, MCQ, CodingQuestion, User, Batch, UserResult, BatchTestTiming, batch_mcq

import os

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///ncet.db'
db.init_app(app)
app.secret_key = 'ncet_secret'

def get_or_404(model, id):
    instance = db.session.get(model, id)
    if instance is None:
        abort(404)
    return instance

# Attempt to add 'test_title' column to 'batch_test_timing' table if not exists
with app.app_context():
    inspector = inspect(db.engine)
    columns = [col['name'] for col in inspector.get_columns('batch_test_timing')]
    if 'test_title' not in columns:
        try:
            db.session.execute(text('ALTER TABLE batch_test_timing ADD COLUMN test_title TEXT'))
            db.session.commit()
            print("✅ 'test_title' column added to batch_test_timing.")
        except Exception as e:
            print(f"❌ Failed to add column 'test_title': {e}")

# Add enumerate to Jinja2 environment globals to fix 'enumerate' undefined error in templates
app.jinja_env.globals.update(enumerate=enumerate)

IST = pytz.timezone('Asia/Kolkata')

def localize_to_ist(dt):
    """
    Ensures a datetime object is timezone-aware IST.
    If naive, assumes it's IST and localizes to IST.
    If timezone-aware, converts it to IST.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        # Assume naive datetime is IST
        return IST.localize(dt)
    return dt.astimezone(IST)

def convert_to_24h(time_str, ampm):
    hour, minute = map(int, time_str.split(':'))
    if ampm == 'PM' and hour != 12:
        hour += 12
    if ampm == 'AM' and hour == 12:
        hour = 0
    return hour, minute


def calculate_mcq_coding_marks(selected_mcq_ids, selected_mcq_status, selected_mcq_answers,
                              selected_coding_ids, selected_coding_status):
    total_marks = 0

    if selected_mcq_ids and selected_mcq_status and selected_mcq_answers:
        for i, mcq_id in enumerate(selected_mcq_ids):
            mcq = db.session.get(MCQ, mcq_id)
            if mcq and i < len(selected_mcq_status) and i < len(selected_mcq_answers):
                status = selected_mcq_status[i]
                user_answer = selected_mcq_answers[i]
                if status == 'answered' and user_answer:
                    # Convert stored answer labels to option texts
                    correct_answer_labels = [ans.strip() for ans in mcq.answer.split(',')]
                    correct_answer_texts = set(get_option_text(mcq, label) for label in correct_answer_labels)

                    # Convert user answer labels to option texts
                    user_answer_labels = [ans.strip() for ans in user_answer.split(',')]
                    user_answer_texts = set(get_option_text(mcq, label) for label in user_answer_labels)

                    if user_answer_texts == correct_answer_texts:
                        total_marks += mcq.marks

    if selected_coding_ids and selected_coding_status:
        for i, cq_id in enumerate(selected_coding_ids):
            cq = db.session.get(CodingQuestion, cq_id)
            if cq and i < len(selected_coding_status):
                status = selected_coding_status[i]
                if status == 'answered':
                    total_marks += cq.marks

    return total_marks

# ================== ROUTES ===================

@app.route('/')
def home():
    return render_template('home.html')

# Helper function to calculate user's total marks for a batch test
def calculate_user_total_marks(user_id, batch):
    total_marks = 0

    # Calculate MCQ marks
    selected_mcq_status = session.get('selected_mcq_status', [])
    selected_mcq_answers = session.get('selected_mcq_answers', [])
    selected_mcq_ids = session.get('selected_mcq_ids', [])

    if selected_mcq_ids and selected_mcq_status and selected_mcq_answers:
        for i, mcq_id in enumerate(selected_mcq_ids):
            mcq = db.session.get(MCQ, mcq_id)
            if mcq and i < len(selected_mcq_status) and i < len(selected_mcq_answers):
                status = selected_mcq_status[i]
                user_answer = selected_mcq_answers[i]
                if status == 'answered' and user_answer:
                    # Convert stored answer labels to option texts
                    correct_answer_labels = [ans.strip() for ans in mcq.answer.split(',')]
                    correct_answer_texts = set(get_option_text(mcq, label) for label in correct_answer_labels)

                    # Convert user answer labels to option texts
                    user_answer_labels = [ans.strip() for ans in user_answer.split(',')]
                    user_answer_texts = set(get_option_text(mcq, label) for label in user_answer_labels)

                    if user_answer_texts == correct_answer_texts:
                        total_marks += mcq.marks

    # Calculate coding question marks
    # For simplicity, assume full marks if answered (no partial grading implemented)
    selected_coding_status = session.get('selected_coding_status', [])
    selected_coding_answers = session.get('selected_coding_answers', [])
    selected_coding_ids = session.get('selected_coding_ids', [])

    if selected_coding_ids and selected_coding_status:
        for i, cq_id in enumerate(selected_coding_ids):
            cq = db.session.get(CodingQuestion, cq_id)
            if cq and i < len(selected_coding_status):
                status = selected_coding_status[i]
                if status == 'answered':
                    total_marks += cq.marks

    return total_marks

@app.route('/result')
def result():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    from datetime import datetime, timedelta

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None

    if not user:
        flash("User not found.", "warning")
        return redirect(url_for('login'))

    now = datetime.utcnow()

    batch_id = request.args.get('batch_id', type=int)
    batch_test_timing_id = request.args.get('batch_test_timing_id', type=int)

    if batch_id:
        batch = db.session.get(Batch, batch_id)
        if not batch:
            flash("Batch not found.", "warning")
            return redirect(url_for('results'))
        # Check if batch belongs to user
        if batch.id != user.batch_id:
            flash("Unauthorized access to batch result.", "danger")
            return redirect(url_for('results'))
    else:
        # Find previous batch test that has ended for the user
        previous_batches = Batch.query.filter(
            Batch.id == user.batch_id,
            Batch.test_end_time != None,
            Batch.test_end_time < now
        ).order_by(Batch.test_end_time.desc()).all()

        if previous_batches:
            batch = previous_batches[0]
        else:
            # If no previous ended batch, fallback to current batch if any
            batch = user.batch

    if not batch:
        flash("No batch assigned to user or no previous test found.", "warning")
        return redirect(url_for('user_dashboard'))

    # Check if user has taken the test for this batch or batch_test_timing
    user_result_check = None
    if batch_test_timing_id:
        user_result_check = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing_id).first()
    else:
        user_result_check = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id).first()

    from datetime import timedelta
    now = datetime.utcnow()

    # Enforce 30 seconds delay only if user has taken the test
    if user_result_check and batch.test_end_time and now < batch.test_end_time + timedelta(seconds=30):
        flash("Results will be available 30 seconds after test end time.", "info")
        return redirect(url_for('user_dashboard'))

    # Calculate user's total marks for the batch or batch_test_timing
    total_marks = 0
    user_result = None

    if batch_test_timing_id:
        user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing_id).first()
        if user_result:
            total_marks = user_result.total_marks
    else:
        # Calculate total marks from session if available
        total_marks = calculate_user_total_marks(user_id, batch)
        user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id).first()
        if not user_result:
            user_result = UserResult(user_id=user_id, batch_id=batch.id, total_marks=total_marks)
            db.session.add(user_result)
        else:
            user_result.total_marks = total_marks
            user_result.timestamp = datetime.utcnow()
        db.session.commit()

    # Get all results for the batch ordered by total_marks descending
    if batch_test_timing_id:
        batch_results = UserResult.query.filter_by(batch_id=batch.id, batch_test_timing_id=batch_test_timing_id).order_by(UserResult.total_marks.desc()).all()
    else:
        batch_results = UserResult.query.filter_by(batch_id=batch.id).order_by(UserResult.total_marks.desc()).all()

    # Calculate user's rank
    rank = 1
    for res in batch_results:
        if res.user_id == user_id:
            break
        rank += 1

    total_users = len(batch_results)

    end_time_plus_30s = None
    if batch.test_end_time:
        end_time_plus_30s = batch.test_end_time + timedelta(seconds=30)

    missed_test = False
    now = datetime.now(IST)

    if batch.test_end_time and now > batch.test_end_time:
        user_result_check = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id).first()
        if not user_result_check:
            missed_test = True

    return render_template('result.html', total_marks=total_marks, rank=rank, total_users=total_users, batch=batch, user=user, end_time_plus_30s=end_time_plus_30s, missed_test=missed_test)

@app.route('/create_batch', methods=['GET', 'POST'])
def create_batch():
    if 'role' not in session or session['role'] != 'admin':
        flash("Unauthorized access.", 'danger')
        return redirect(url_for('login'))

    batches = Batch.query.all()

    if request.method == 'POST':
        batch_name = request.form.get('batch_name')
        if batch_name:
            existing_batch = db.session.query(Batch).filter_by(name=batch_name).first()
            if existing_batch:
                flash("Batch name already exists.", "warning")
                # Redirect to assign_batch_timings page for existing batch
                return redirect(url_for('assign_batch_timings', batch_id=existing_batch.id))
            else:
                new_batch = Batch(name=batch_name)
                db.session.add(new_batch)
                db.session.commit()
                flash(f"Batch '{batch_name}' created successfully.", "success")
                return redirect(url_for('create_batch'))
        else:
            flash("Please enter a batch name.", "warning")

    return render_template('create_batch.html', batches=batches)

@app.route('/assign_batch_timings/<int:batch_id>', methods=['GET', 'POST'])
def assign_batch_timings(batch_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batch = Batch.query.get_or_404(batch_id)

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'done':
            return redirect(url_for('admin_dashboard'))
        elif action == 'include_questions':
            return redirect(url_for('assign_questions_to_batch', batch_id=batch_id))
        elif action == 'save':
            test_title = request.form.get('test_title')

            test_start_date = request.form.get('start_date')
            test_start_time = request.form.get('start_time')
            test_start_ampm = request.form.get('start_ampm')

            test_end_date = request.form.get('end_date')
            test_end_time = request.form.get('end_time')
            test_end_ampm = request.form.get('end_ampm')

            mcq_start_time = request.form.get('mcq_start_time')
            mcq_start_ampm = request.form.get('mcq_start_ampm')

            mcq_end_time = request.form.get('mcq_end_time')
            mcq_end_ampm = request.form.get('mcq_end_ampm')

            coding_start_time = request.form.get('coding_start_time')
            coding_start_ampm = request.form.get('coding_start_ampm')

            coding_end_time = request.form.get('coding_end_time')
            coding_end_ampm = request.form.get('coding_end_ampm')

            try:
                if test_title:
                    batch.test_title = test_title

                if test_start_date and test_start_time and test_start_ampm:
                    sh, sm = convert_to_24h(test_start_time, test_start_ampm)
                    batch.test_start_time = datetime.strptime(test_start_date, '%Y-%m-%d').replace(hour=sh, minute=sm, second=0, microsecond=0)
                else:
                    batch.test_start_time = None

                if test_end_date and test_end_time and test_end_ampm:
                    eh, em = convert_to_24h(test_end_time, test_end_ampm)
                    batch.test_end_time = datetime.strptime(test_end_date, '%Y-%m-%d').replace(hour=eh, minute=em, second=0, microsecond=0)
                else:
                    batch.test_end_time = None

                # For MCQ start time, use test_start_date with mcq_start_time
                if test_start_date and mcq_start_time and mcq_start_ampm:
                    msh, msm = convert_to_24h(mcq_start_time, mcq_start_ampm)
                    batch.mcq_start_time = datetime.strptime(test_start_date, '%Y-%m-%d').replace(hour=msh, minute=msm, second=0, microsecond=0)
                else:
                    batch.mcq_start_time = None

                # For MCQ end time, use test_end_date with mcq_end_time
                if test_end_date and mcq_end_time and mcq_end_ampm:
                    meh, mem = convert_to_24h(mcq_end_time, mcq_end_ampm)
                    batch.mcq_end_time = datetime.strptime(test_end_date, '%Y-%m-%d').replace(hour=meh, minute=mem, second=0, microsecond=0)
                else:
                    batch.mcq_end_time = None

                # For coding start time, use test_start_date with coding_start_time
                if test_start_date and coding_start_time and coding_start_ampm:
                    csh, csm = convert_to_24h(coding_start_time, coding_start_ampm)
                    batch.coding_start_time = datetime.strptime(test_start_date, '%Y-%m-%d').replace(hour=csh, minute=csm, second=0, microsecond=0)
                else:
                    batch.coding_start_time = None

                # For coding end time, use test_end_date with coding_end_time
                if test_end_date and coding_end_time and coding_end_ampm:
                    ceh, cem = convert_to_24h(coding_end_time, coding_end_ampm)
                    batch.coding_end_time = datetime.strptime(test_end_date, '%Y-%m-%d').replace(hour=ceh, minute=cem, second=0, microsecond=0)
                else:
                    batch.coding_end_time = None

                # Synchronize with BatchTestTiming record only if test_start_time and test_end_time are set
                if batch.test_start_time is not None and batch.test_end_time is not None:
                    batch_test_timing = BatchTestTiming.query.filter_by(batch_id=batch.id, test_start_time=batch.test_start_time, test_end_time=batch.test_end_time).first()
                    if not batch_test_timing:
                        batch_test_timing = BatchTestTiming(batch_id=batch.id)
                        db.session.add(batch_test_timing)

                    batch_test_timing.test_title = batch.test_title
                    batch_test_timing.test_start_time = batch.test_start_time
                    batch_test_timing.test_end_time = batch.test_end_time
                    batch_test_timing.mcq_start_time = batch.mcq_start_time
                    batch_test_timing.mcq_end_time = batch.mcq_end_time
                    batch_test_timing.coding_start_time = batch.coding_start_time
                    batch_test_timing.coding_end_time = batch.coding_end_time

                    db.session.commit()
                    flash("Batch timings updated successfully with separate test, MCQ, and coding times.", 'success')
                    # Reload the same page after saving
                    return redirect(url_for('assign_batch_timings', batch_id=batch_id))
                else:
                    flash("Test start time and end time must be set to update batch timings.", "warning")
                    return redirect(url_for('assign_batch_timings', batch_id=batch_id))
            except Exception as e:
                flash(f"Error updating timings: {str(e)}", 'danger')
                print(f"ERROR: Exception during timing update: {e}")

    return render_template('assign_batch_timings.html', batch=batch)

@app.route('/modify_batch_mcqs/<int:batch_id>', methods=['GET', 'POST'])
def modify_batch_mcqs(batch_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batch = Batch.query.get_or_404(batch_id)
    show_done_button = False

    if request.method == 'POST':
        import json
        mcqs_data_json = request.form.get('mcqs_data')
        apply_mode = request.form.get('apply_mode_all', 'change_both')
        if not mcqs_data_json:
            flash("No MCQ data received!", "error")
            return redirect(url_for('modify_batch_mcqs', batch_id=batch.id))

        try:
            mcqs_data = json.loads(mcqs_data_json)
        except json.JSONDecodeError:
            flash("Invalid MCQ data format!", "error")
            return redirect(url_for('modify_batch_mcqs', batch_id=batch.id))

        # Get existing mcq_ids associated with batch
        existing_mcq_ids = {mcq.id for mcq in batch.mcqs}

        # Prepare a dict to hold order for each mcq_id
        mcq_order_map = {}

        for mcq_data in mcqs_data:
            mcq_id = int(mcq_data.get('mcqId'))
            order = int(mcq_data.get('order'))
            question_text = mcq_data.get('question', '')
            options_data = mcq_data.get('options', [])

            mcq_order_map[mcq_id] = order

            mcq = db.session.get(MCQ, mcq_id)
            if mcq:
                if mcq_id not in existing_mcq_ids:
                    batch.mcqs.append(mcq)

                if apply_mode == 'change_id':
                    # Only update order (question ID)
                    # Do not change question or options
                    pass
                elif apply_mode == 'change_options':
                    # Only update options
                    option_labels = ['a', 'b', 'c', 'd']
                    for i, label in enumerate(option_labels):
                        if i < len(options_data):
                            option_text = options_data[i]['text'].strip()
                        else:
                            option_text = ''
                        if label == 'a':
                            mcq.option_a = f"{label}. {option_text}"
                        elif label == 'b':
                            mcq.option_b = f"{label}. {option_text}"
                        elif label == 'c':
                            mcq.option_c = f"{label}. {option_text}"
                        elif label == 'd':
                            mcq.option_d = f"{label}. {option_text}"
                else:  # change_both
                    # Update question and options
                    mcq.question = question_text.strip()
                    option_labels = ['a', 'b', 'c', 'd']
                    for i, label in enumerate(option_labels):
                        if i < len(options_data):
                            option_text = options_data[i]['text'].strip()
                        else:
                            option_text = ''
                        if label == 'a':
                            mcq.option_a = f"{label}. {option_text}"
                        elif label == 'b':
                            mcq.option_b = f"{label}. {option_text}"
                        elif label == 'c':
                            mcq.option_c = f"{label}. {option_text}"
                        elif label == 'd':
                            mcq.option_d = f"{label}. {option_text}"

        # Now update the order in the batch_mcq association table for all mcqs
        for mcq_id, order in mcq_order_map.items():
            stmt = batch_mcq.update().where(
                (batch_mcq.c.batch_id == batch.id) & (batch_mcq.c.mcq_id == mcq_id)
            ).values(order=order)
            result = db.session.execute(stmt)
            # If no rows updated, insert new association with order
            if result.rowcount == 0:
                insert_stmt = batch_mcq.insert().values(batch_id=batch.id, mcq_id=mcq_id, order=order)
                db.session.execute(insert_stmt)

        # Increment batch_mcq_version to indicate MCQ modifications
        batch.batch_mcq_version += 1
        db.session.add(batch)
        db.session.flush()
        db.session.commit()
        db.session.expire_all()

        flash(f"MCQs updated for batch '{batch.name}' successfully!", 'success')

        # Clear MCQ-related session data
        session.pop('mcq_ids', None)
        session.pop('mcq_status', None)
        session.pop('mcq_answers', None)
        session.pop('batch_mcq_version', None)

        return redirect(url_for('modify_batch_mcqs', batch_id=batch.id))

    from sqlalchemy import asc
    # Query batch MCQs ordered by batch_mcq.order
    batch_mcqs = db.session.query(MCQ).join(batch_mcq, (batch_mcq.c.mcq_id == MCQ.id)).filter(
        batch_mcq.c.batch_id == batch.id).order_by(asc(batch_mcq.c.order)).all()
    assigned_mcq_ids = [m.id for m in batch_mcqs]
    # Prepare options list for each MCQ in order [option_a, option_b, option_c, option_d]
    for mcq in batch_mcqs:
        mcq.options_list = [
            mcq.option_a,
            mcq.option_b,
            mcq.option_c,
            mcq.option_d
        ]

    return render_template('modify_batch_mcqs.html', batch=batch, all_mcqs=batch_mcqs,
                           assigned_mcq_ids=assigned_mcq_ids, show_done_button=show_done_button)



@app.route('/batch_test_timings/<int:batch_id>')
def batch_test_timings(batch_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batch = Batch.query.get_or_404(batch_id)
    timings = BatchTestTiming.query.filter_by(batch_id=batch_id).order_by(BatchTestTiming.test_start_time.asc()).all()
    batches = Batch.query.all()

    return render_template('batch_test_timings.html', batch=batch, timings=timings, batches=batches, questions=batch.coding_questions, mcqs=batch.mcqs)

@app.route('/signup', methods=['GET', 'POST'])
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
            return redirect(url_for('login'))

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
            return redirect(url_for('login'))

        else:
            error = "Invalid role selected."
            return render_template('signup.html', error=error)

    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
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
                return redirect(url_for('admin_dashboard'))
            else:
                return redirect(url_for('user_dashboard'))
        else:
            flash('Invalid email or password', 'danger')
            return render_template('login.html')

    return render_template('login.html')

@app.route('/admin_dashboard')
def admin_dashboard():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batches = Batch.query.all()
    questions = CodingQuestion.query.all()
    mcqs = MCQ.query.all()

    return render_template('admin_dashboard.html', batches=batches, questions=questions, mcqs=mcqs)

@app.route('/user_dashboard')
def user_dashboard():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None

    if not user:
        flash("User not found.", 'danger')
        return redirect(url_for('login'))

    current_test_status = "No Test Assigned"
    test_active_for_button = False
    
    past_tests_display = []

    if user.batch_id:
        batch = db.session.get(Batch, user.batch_id)
        now_ist = datetime.now(IST)

        # Localize batch times to IST before comparison
        test_start_ist = localize_to_ist(batch.test_start_time) if batch.test_start_time else None
        test_end_ist = localize_to_ist(batch.test_end_time) if batch.test_end_time else None
        mcq_start_ist = localize_to_ist(batch.mcq_start_time) if batch.mcq_start_time else None
        mcq_end_ist = localize_to_ist(batch.mcq_end_time) if batch.mcq_end_time else None
        coding_start_ist = localize_to_ist(batch.coding_start_time) if batch.coding_start_time else None
        coding_end_ist = localize_to_ist(batch.coding_end_time) if batch.coding_end_time else None

        # Check if user has completed the test by querying UserResult for current batch and batch_test_timing
        batch_test_timing = BatchTestTiming.query.filter(
            BatchTestTiming.batch_id == batch.id,
            BatchTestTiming.test_start_time == batch.test_start_time,
            BatchTestTiming.test_end_time == batch.test_end_time
        ).first()

        user_result = None
        if batch_test_timing:
            user_result = UserResult.query.filter_by(user_id=user.id, batch_id=batch.id, batch_test_timing_id=batch_test_timing.id).first()
        else:
            user_result = UserResult.query.filter_by(user_id=user.id, batch_id=batch.id).first()

        # Determine current test status based on batch timings and user_started_test session flag
        if user_result:
            current_test_status = "Test Taken"
            test_active_for_button = False
        else:
            # If no result, check session flag user_started_test
            user_started_test = session.get('user_started_test', False)

            if test_start_ist and test_end_ist:
                if now_ist < test_start_ist:
                    current_test_status = "Test Not Started"
                    test_active_for_button = False
                elif test_start_ist <= now_ist <= test_end_ist:
                    current_test_status = "Test Active"
                    test_active_for_button = True
                elif now_ist > test_end_ist:
                    current_test_status = "Test Ended"
                    test_active_for_button = False
                else:
                    current_test_status = "Invalid Timings"
                    test_active_for_button = False

                # If user has started test and current time is before test end, keep button active
                if user_started_test and now_ist <= test_end_ist:
                    test_active_for_button = True
                    current_test_status = "Test Active"
            else:
                current_test_status = "Timings Not Set for Batch"
                test_active_for_button = False

        # Determine access based on MCQ and Coding timings
        mcq_access_allowed = False
        coding_access_allowed = False

        if mcq_start_ist and mcq_end_ist and mcq_start_ist <= now_ist <= mcq_end_ist:
            mcq_access_allowed = True

        if coding_start_ist and coding_end_ist and coding_start_ist <= now_ist <= coding_end_ist:
            coding_access_allowed = True

        # Adjust test_active_for_button based on MCQ or Coding access
        if mcq_access_allowed or coding_access_allowed:
            test_active_for_button = True
            current_test_status = "Test Active"

        # Prepare current_test_timing-like object from batch fields for template
        class CurrentTestTiming:
            def __init__(self, batch):
                self.test_title = batch.test_title
                self.test_start_time = batch.test_start_time
                self.test_end_time = batch.test_end_time
                self.mcq_start_time = batch.mcq_start_time
                self.mcq_end_time = batch.mcq_end_time
                self.coding_start_time = batch.coding_start_time
                self.coding_end_time = batch.coding_end_time
                self.batch_id = batch.id

        current_test_timing = CurrentTestTiming(batch)

        # For past tests, use BatchTestTiming records if any, else fallback to batch
        batch_test_timings = BatchTestTiming.query.filter_by(batch_id=batch.id).order_by(BatchTestTiming.test_start_time.desc()).all()

        for timing_item in batch_test_timings:
            # Exclude current test if active
            if (timing_item.test_start_time == batch.test_start_time and
                timing_item.test_end_time == batch.test_end_time and
                test_active_for_button):
                continue

            timing_end_ist = localize_to_ist(timing_item.test_end_time)
            user_result_for_past_test = UserResult.query.filter_by(
                user_id=user.id,
                batch_id=batch.id,
                batch_test_timing_id=timing_item.id
            ).first()

            status_for_past_test = "N/A"
            if user_result_for_past_test:
                status_for_past_test = "Test Taken"
            elif timing_end_ist and timing_end_ist < now_ist:
                status_for_past_test = "Test Missed"
            elif timing_end_ist and timing_end_ist >= now_ist:
                status_for_past_test = "Future/Active (Past Section)"

            past_tests_display.append({
                'test_timing': timing_item,
                'status': status_for_past_test
            })

    else:
        current_test_timing = None
        current_test_status = "No Batch Assigned"
        test_active_for_button = False

    return render_template('user_dashboard.html',
                           user=user,
                           current_test_timing=current_test_timing,
                           current_test_status=current_test_status,
                           test_active_for_button=test_active_for_button,
                           past_tests=past_tests_display)
@app.route('/start_test', methods=['GET'])
def start_test():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    # Get current time in IST
    now_ist = datetime.now(IST) # Get current timezone-aware IST

    # Localize batch times to IST before comparison
    mcq_start = localize_to_ist(batch.mcq_start_time)
    mcq_end = localize_to_ist(batch.mcq_end_time)
    coding_start = localize_to_ist(batch.coding_start_time)
    coding_end = localize_to_ist(batch.coding_end_time)

    mcq_access_allowed = False
    coding_access_allowed = False

    if mcq_start and mcq_end and mcq_start <= now_ist <= mcq_end:
        mcq_access_allowed = True

    if coding_start and coding_end and coding_start <= now_ist <= coding_end:
        coding_access_allowed = True

    # Debug prints for timing and access (these are extremely useful!)
    print(f"DEBUG: Current IST={now_ist}")
    print(f"DEBUG: MCQ: Start={mcq_start}, End={mcq_end}, Allowed={mcq_access_allowed}")
    print(f"DEBUG: Coding: Start={coding_start}, End={coding_end}, Allowed={coding_access_allowed}")

    mcq_button_url = url_for('mcq_solve_user', index=0) if mcq_access_allowed else None
    coding_button_url = url_for('coding_solve', index=0) if coding_access_allowed else None

    mcqs = batch.mcqs if batch.mcqs else []
    questions = batch.coding_questions if batch.coding_questions else []

    return render_template('start_test.html', mcq_active=mcq_access_allowed, coding_active=coding_access_allowed,
                           mcq_button_url=mcq_button_url, coding_button_url=coding_button_url,
                           mcqs=mcqs, questions=questions)

def get_option_text(mcq, label):
    # Map label to option text without label prefix
    option_map = {
        'a': mcq.option_a[3:].strip() if mcq.option_a and len(mcq.option_a) > 3 else '',
        'b': mcq.option_b[3:].strip() if mcq.option_b and len(mcq.option_b) > 3 else '',
        'c': mcq.option_c[3:].strip() if mcq.option_c and len(mcq.option_c) > 3 else '',
        'd': mcq.option_d[3:].strip() if mcq.option_d and len(mcq.option_d) > 3 else '',
    }
    return option_map.get(label, '')

@app.route('/complete_test', methods=['POST'])
def complete_test():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    from datetime import datetime
    now = datetime.utcnow()

    # Find current or latest batch test timing for the batch
    batch_test_timing = BatchTestTiming.query.filter(
        BatchTestTiming.batch_id == batch.id,
        BatchTestTiming.test_start_time <= now,
        BatchTestTiming.test_end_time >= now
    ).first()

    if not batch_test_timing:
        # If no current test timing, get latest ended test timing
        batch_test_timing = BatchTestTiming.query.filter(
        BatchTestTiming.batch_id == batch.id,
        BatchTestTiming.test_end_time < now
    ).order_by(BatchTestTiming.test_end_time.desc()).first()

    # Calculate total marks from session data
    total_marks = 0

    # Calculate MCQ marks
    selected_mcq_status = session.get('selected_mcq_status', [])
    selected_mcq_answers = session.get('selected_mcq_answers', [])
    selected_mcq_ids = session.get('selected_mcq_ids', [])

    if selected_mcq_ids and selected_mcq_status and selected_mcq_answers:
        for i, mcq_id in enumerate(selected_mcq_ids):
            mcq = db.session.get(MCQ, mcq_id)
            if mcq and i < len(selected_mcq_status) and i < len(selected_mcq_answers):
                status = selected_mcq_status[i]
                user_answer = selected_mcq_answers[i]
                if status == 'answered' and user_answer:
                    # Convert stored answer labels to option texts
                    correct_answer_labels = [ans.strip() for ans in mcq.answer.split(',')]
                    correct_answer_texts = set(get_option_text(mcq, label) for label in correct_answer_labels)

                    # Convert user answer labels to option texts
                    user_answer_labels = [ans.strip() for ans in user_answer.split(',')]
                    user_answer_texts = set(get_option_text(mcq, label) for label in user_answer_labels)

                    if user_answer_texts == correct_answer_texts:
                        total_marks += mcq.marks

    # Calculate coding question marks
    selected_coding_status = session.get('selected_coding_status', [])
    selected_coding_answers = session.get('selected_coding_answers', [])
    selected_coding_ids = session.get('selected_coding_ids', [])

    if selected_coding_ids and selected_coding_status:
        for i, cq_id in enumerate(selected_coding_ids):
            cq = db.session.get(CodingQuestion, cq_id)
            if cq and i < len(selected_coding_status):
                status = selected_coding_status[i]
                if status == 'answered':
                    total_marks += cq.marks

    # Save or update UserResult for this user, batch, and batch_test_timing
    user_result = None
    if batch_test_timing:
        user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing.id).first()

    from datetime import datetime
    if not user_result:
        user_result = UserResult(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing.id if batch_test_timing else None, total_marks=total_marks, timestamp=datetime.utcnow())
        db.session.add(user_result)
    else:
        user_result.total_marks = total_marks
        user_result.timestamp = datetime.utcnow()
    db.session.commit()

    # Set session flag to indicate test completed
    session['test_completed'] = True

    flash("Test completed and results calculated successfully.", "success")
    return redirect(url_for('user_dashboard'))

@app.route('/start_selected_mcqs', methods=['POST'])
def start_selected_mcqs():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    selected_mcq_ids = request.form.getlist('selected_mcqs')
    if not selected_mcq_ids:
        flash("Please select at least one MCQ to start.", "warning")
        return redirect(url_for('start_test'))

    # Store selected MCQ IDs in session
    session['selected_mcq_ids'] = [int(mid) for mid in selected_mcq_ids]
    session['selected_mcq_index'] = 0

    return redirect(url_for('solve_selected_mcqs', index=0))

@app.route('/solve_selected_mcqs/<int:index>', methods=['GET', 'POST'])
def solve_selected_mcqs(index):
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    selected_mcq_ids = session.get('selected_mcq_ids')
    if not selected_mcq_ids:
        flash("No selected MCQs found. Please select MCQs to solve.", "warning")
        return redirect(url_for('start_test'))

    total = len(selected_mcq_ids)
    if index < 0 or index >= total:
        flash("Invalid MCQ index.", "warning")
        return redirect(url_for('solve_selected_mcqs', index=0))

    mcq_id = selected_mcq_ids[index]
    mcq = get_or_404(MCQ, mcq_id)

    # Initialize or get session data for answers and status
    if 'selected_mcq_status' not in session or len(session.get('selected_mcq_status', [])) != total:
        session['selected_mcq_status'] = ['unanswered'] * total
        session['selected_mcq_answers'] = [None] * total

    selected_mcq_status = session['selected_mcq_status']
    selected_mcq_answers = session['selected_mcq_answers']

    if request.method == 'POST':
        if 'skip' in request.form:
            selected_mcq_status[index] = 'skipped'
            selected_mcq_answers[index] = None
            session['selected_mcq_status'] = selected_mcq_status
            session['selected_mcq_answers'] = selected_mcq_answers
            session['selected_mcq_index'] = index + 1
            if index + 1 < total:
                return redirect(url_for('solve_selected_mcqs', index=index + 1))
            else:
                flash("Completed selected MCQs.", "success")
                return redirect(url_for('mcq_summary'))
        else:
            selected_answers = request.form.getlist('answer')
            if selected_answers:
                selected_mcq_status[index] = 'answered'
                selected_mcq_answers[index] = ','.join(selected_answers)
                session['selected_mcq_status'] = selected_mcq_status
                session['selected_mcq_answers'] = selected_mcq_answers
                flash(f"You selected option(s) {', '.join(selected_answers)} for the question.", "info")
                session['selected_mcq_index'] = index + 1
                if index + 1 < total:
                    return redirect(url_for('solve_selected_mcqs', index=index + 1))
                else:
                    flash("Completed selected MCQs.", "success")
                    return redirect(url_for('mcq_summary'))
            else:
                flash("Please select at least one option or skip.", "warning")

    return render_template('mcq_solve.html', mcq=mcq, total=total, index=index,
                           mcq_status=selected_mcq_status, mcq_answers=selected_mcq_answers, mcq_ids=selected_mcq_ids)

@app.route('/start_selected_coding', methods=['POST'])
def start_selected_coding():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    selected_coding_ids = request.form.getlist('selected_coding')
    if not selected_coding_ids:
        flash("Please select at least one coding question to start.", "warning")
        return redirect(url_for('start_test'))

    # Store selected coding question IDs in session
    session['selected_coding_ids'] = [int(cid) for cid in selected_coding_ids]
    session['selected_coding_index'] = 0

    return redirect(url_for('solve_selected_coding', index=0))

@app.route('/solve_selected_coding/<int:index>', methods=['GET', 'POST'])
def solve_selected_coding(index):
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    selected_coding_ids = session.get('selected_coding_ids')
    if not selected_coding_ids:
        flash("No selected coding questions found. Please select coding questions to solve.", "warning")
        return redirect(url_for('start_test'))

    total = len(selected_coding_ids)
    if index < 0 or index >= total:
        flash("Invalid coding question index.", "warning")
        return redirect(url_for('solve_selected_coding', index=0))

    question_id = selected_coding_ids[index]
    question = CodingQuestion.query.get_or_404(question_id)

    # Initialize or get session data for answers and status
    if 'selected_coding_status' not in session or len(session.get('selected_coding_status', [])) != total:
        session['selected_coding_status'] = ['unanswered'] * total
        session['selected_coding_answers'] = [None] * total

    coding_status = session['selected_coding_status']
    coding_answers = session['selected_coding_answers']

    result = None

    if request.method == 'POST':
        if 'skip' in request.form:
            coding_status[index] = 'skipped'
            session['selected_coding_status'] = coding_status
            session['selected_coding_index'] = index + 1
            if index + 1 < total:
                return redirect(url_for('solve_selected_coding', index=index + 1))
            else:
                flash("Completed selected coding questions.", "success")
                return redirect(url_for('start_test'))
        else:
            code = request.form.get('code')
            language = request.form.get('language')
            if code and language:
                coding_status[index] = 'answered'
                coding_answers[index] = code
                session['selected_coding_status'] = coding_status
                session['selected_coding_answers'] = coding_answers
                flash("Code submitted successfully.", "success")
                # Run code and get result
                run_result = run_code_for_question(code, language, question)
                result = {
                    'passed': run_result.get('passed', False),
                    'message': run_result.get('message', ''),
                    'obtained_marks': question.marks if run_result.get('passed', False) else 0,
                    'total_marks': question.marks,
                    'expected_output_visible': run_result.get('expected_output_visible', ''),
                    'user_output_visible': run_result.get('user_output_visible', ''),
                    'expected_output_hidden': run_result.get('expected_output_hidden', ''),
                    'user_output_hidden': run_result.get('user_output_hidden', ''),
                    'error': run_result.get('error', '')
                }
                session['selected_coding_index'] = index + 1
                if index + 1 < total:
                    return redirect(url_for('solve_selected_coding', index=index + 1))
                else:
                    flash("Completed selected coding questions.", "success")
                    return redirect(url_for('start_test'))
            else:
                flash("Please provide code and select language.", "warning")

    return render_template('solve_question.html', question=question, result=result, total=total, index=index, coding_status=coding_status)


@app.route('/coding_solve/<int:index>', methods=['GET', 'POST'])
def coding_solve(index):
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    coding_questions = batch.coding_questions
    total = len(coding_questions)

    if index < 0 or index >= total:
        flash("Invalid question index.", "warning")
        return redirect(url_for('coding_solve', index=0))

    question = coding_questions[index]

    if index == 0:
        session['coding_status'] = ['unanswered'] * total
        session['coding_answers'] = [None] * total
        session['coding_marks'] = [0] * total

    coding_status = session.get('coding_status', ['unanswered'] * total)
    coding_answers = session.get('coding_answers', [None] * total)
    coding_marks = session.get('coding_marks', [0] * total)

    result = None

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'skip':
            coding_status[index] = 'skipped'
            coding_marks[index] = 0
            session['coding_status'] = coding_status
            session['coding_marks'] = coding_marks
            if index + 1 < total:
                return redirect(url_for('coding_solve', index=index + 1))
            else:
                return redirect(url_for('start_test'))
        elif action == 'prev':
            if index > 0:
                return redirect(url_for('coding_solve', index=index - 1))
            else:
                flash("This is the first question.", "info")
        # Removed 'next' action handling as per user request
        else:  # Submit action
            code = request.form.get('code')
            language = request.form.get('language')
            if code is None or code.strip() == '':
                # Treat empty code as zero marks and move on
                coding_status[index] = 'answered'
                coding_marks[index] = 0
                session['coding_status'] = coding_status
                session['coding_marks'] = coding_marks
                flash("No code submitted. Question marked as 0.", "warning")
                if index + 1 < total:
                    return redirect(url_for('coding_solve', index=index + 1))
                else:
                    return redirect(url_for('start_test'))
            elif code and language:
                from ncet.run_code_fixed import run_code_for_question
                coding_status[index] = 'answered'
                coding_answers[index] = code

                run_result = run_code_for_question(code, language, question)

                total_test_cases = 2  # visible + hidden
                passed_test_cases = 0
                if run_result.get('passed_visible', False):
                    passed_test_cases += 1
                if run_result.get('passed_hidden', False):
                    passed_test_cases += 1

                full_marks = question.marks or 0
                obtained_marks = int(full_marks * (passed_test_cases / total_test_cases)) if total_test_cases > 0 else 0

                coding_marks[index] = obtained_marks

                session['coding_status'] = coding_status
                session['coding_answers'] = coding_answers
                session['coding_marks'] = coding_marks

                # Persist obtained marks for this question in UserResult or related model
                from datetime import datetime
                now = datetime.utcnow()

                # Find or create UserResult for this batch and user
                batch_test_timing = BatchTestTiming.query.filter(
                    BatchTestTiming.batch_id == batch.id,
                    BatchTestTiming.test_start_time <= now,
                    BatchTestTiming.test_end_time >= now
                ).first()

                if not batch_test_timing:
                    batch_test_timing = BatchTestTiming.query.filter(
                        BatchTestTiming.batch_id == batch.id,
                        BatchTestTiming.test_end_time < now
                    ).order_by(BatchTestTiming.test_end_time.desc()).first()

                user_result = None
                if batch_test_timing:
                    user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing.id).first()

                if not user_result:
                    user_result = UserResult(user_id=user_id, batch_id=batch.id, batch_test_timing_id=batch_test_timing.id if batch_test_timing else None, total_marks=0, timestamp=now)
                    db.session.add(user_result)

                # Update total marks by summing all coding_marks and MCQ marks
                total_coding_marks = sum(coding_marks)
                # Calculate MCQ marks from session
                selected_mcq_status = session.get('selected_mcq_status', [])
                selected_mcq_answers = session.get('selected_mcq_answers', [])
                selected_mcq_ids = session.get('selected_mcq_ids', [])
                total_mcq_marks = 0
                if selected_mcq_ids and selected_mcq_status and selected_mcq_answers:
                    for i, mcq_id in enumerate(selected_mcq_ids):
                        mcq = db.session.get(MCQ, mcq_id)
                        if mcq and i < len(selected_mcq_status) and i < len(selected_mcq_answers):
                            status = selected_mcq_status[i]
                            user_answer = selected_mcq_answers[i]
                            if status == 'answered' and user_answer:
                                correct_answer_labels = [ans.strip() for ans in mcq.answer.split(',')]
                                correct_answer_texts = set(get_option_text(mcq, label) for label in correct_answer_labels)
                                user_answer_labels = [ans.strip() for ans in user_answer.split(',')]
                                user_answer_texts = set(get_option_text(mcq, label) for label in user_answer_labels)
                                if user_answer_texts == correct_answer_texts:
                                    total_mcq_marks += mcq.marks

                user_result.total_marks = total_coding_marks + total_mcq_marks
                user_result.timestamp = now
                db.session.commit()

                flash("Code submitted successfully.", "success")

                result = {
                    'passed': run_result.get('passed', False),
                    'message': run_result.get('message', ''),
                    'obtained_marks': obtained_marks,
                    'total_marks': full_marks
                }

                # Redirect to next question or start_test page after submit
                if index + 1 < total:
                    return redirect(url_for('coding_solve', index=index + 1))
                else:
                    return redirect(url_for('start_test'))
            else:
            # If code or language not provided, mark question 0 and move on
                coding_status[index] = 'answered'
                coding_marks[index] = 0
                session['coding_status'] = coding_status
                session['coding_marks'] = coding_marks
                flash("No code submitted. Question marked as 0.", "warning")
            if index + 1 < total:
                return redirect(url_for('coding_solve', index=index + 1))
            else:
                return redirect(url_for('start_test'))

    return render_template('solve_question.html', question=question, result=result, total=total, index=index, coding_status=coding_status)

    return render_template('solve_question.html', question=question, result=result, total=total, index=index, coding_status=coding_status)

@app.route('/mcq_solve_user/<int:index>', methods=['GET', 'POST'])
def mcq_solve_user(index):
    print(f"DEBUG: Entered mcq_solve_user with index={index}")
    if 'role' not in session or session['role'] != 'user':
        print("DEBUG: User not logged in or role not user")
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = User.query.get(user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        print("DEBUG: No batch assigned to user")
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    from datetime import datetime
    now = datetime.now(IST)

    # Check if current time is before MCQ start time
    if batch.mcq_start_time and now < localize_to_ist(batch.mcq_start_time):
        print(f"DEBUG: Current time {now} is before MCQ start time {batch.mcq_start_time}")
        remaining = localize_to_ist(batch.mcq_start_time) - now
        minutes, seconds = divmod(int(remaining.total_seconds()), 60)
        flash(f"You can start test in {minutes:02d}:{seconds:02d} minutes.", "info")
        flash("DEBUG: Redirected because current time is before MCQ start time.", "debug")
        return redirect(url_for('start_test'))

    # Check MCQ access timing
    if not (batch.mcq_start_time and batch.mcq_end_time and localize_to_ist(batch.mcq_start_time) <= now <= localize_to_ist(batch.mcq_end_time)):
        print(f"DEBUG: Current time {now} is outside MCQ access window {batch.mcq_start_time} - {batch.mcq_end_time}")
        flash("MCQ solving is not allowed at this time.", "warning")
        flash("DEBUG: Redirected because current time is outside MCQ access window.", "debug")
        return redirect(url_for('start_test'))

    if batch.test_end_time and now > localize_to_ist(batch.test_end_time):
        print(f"DEBUG: Test end time {batch.test_end_time} has passed current time {now}")
        flash("The test has ended. You can no longer take the test.", "warning")
        flash("DEBUG: Redirected because test end time has passed.", "debug")
        return redirect(url_for('user_dashboard'))

    from sqlalchemy import asc
    mcqs = db.session.query(MCQ).join(batch_mcq, (batch_mcq.c.mcq_id == MCQ.id)).filter(batch_mcq.c.batch_id == batch.id).order_by(asc(batch_mcq.c.order)).all()
    total = len(mcqs)

    # Validate index to be within range
    if index < 0:
        index = 0
    elif index >= total:
        index = total - 1 if total > 0 else 0

    # Reset session data if MCQ list changed or batch_mcq_version changed
    mcq_ids = [m.id for m in mcqs]
    batch_version = batch.batch_mcq_version
    if ('mcq_ids' not in session or session['mcq_ids'] != mcq_ids or
        'batch_mcq_version' not in session or session['batch_mcq_version'] != batch_version):
        print("DEBUG: Resetting MCQ session data due to list or version change")
        session['mcq_ids'] = mcq_ids
        session['mcq_status'] = ['unanswered'] * total
        session['mcq_answers'] = [None] * total
        session['batch_mcq_version'] = batch_version

    mcq_status = session.get('mcq_status', ['unanswered'] * total)
    mcq_answers = session.get('mcq_answers', [None] * total)

    # Ensure mcq_status and mcq_answers length matches total
    if len(mcq_status) != total:
        print("DEBUG: Resetting mcq_status length to match total")
        mcq_status = ['unanswered'] * total
        session['mcq_status'] = mcq_status
    if len(mcq_answers) != total:
        print("DEBUG: Resetting mcq_answers length to match total")
        mcq_answers = [None] * total
        session['mcq_answers'] = mcq_answers

    mcq = mcqs[index] if total > 0 else None

    # Track last question index in session for returning from summary
    session['last_mcq_index'] = index

    if request.method == 'POST':
        print(f"DEBUG: POST request with form keys: {list(request.form.keys())}")
        if 'skip' in request.form:
            # On last question skip, do not change status, just stay
            if index != total - 1:
                mcq_status[index] = 'skipped'
                session['mcq_status'] = mcq_status
            return redirect(url_for('mcq_solve_user', index=index))

        elif 'review' in request.form:
            # Always mark current question as review regardless of position
            mcq_status[index] = 'review'
            session['mcq_status'] = mcq_status
            flash(f"Question {index + 1} marked for review.", "info")
            return redirect(url_for('mcq_solve_user', index=index))

        elif 'next' in request.form:
            selected_answers = request.form.getlist('answer')
            if selected_answers:
                mcq_status[index] = 'answered'
                mcq_answers[index] = ','.join(selected_answers)
                session['mcq_status'] = mcq_status
                session['mcq_answers'] = mcq_answers
                flash(f"You selected option(s) {', '.join(selected_answers)}.", "info")
            if index == total - 1:
                # Stay on last question page
                return redirect(url_for('mcq_solve_user', index=index))
            else:
                return redirect(url_for('mcq_solve_user', index=index + 1))

        elif 'prev' in request.form:
            return redirect(url_for('mcq_solve_user', index=index - 1 if index > 0 else 0))

        elif 'finish' in request.form:
            selected_answers = request.form.getlist('answer')
            if selected_answers:
                mcq_status[index] = 'answered'
                mcq_answers[index] = ','.join(selected_answers)
                session['mcq_status'] = mcq_status
                session['mcq_answers'] = mcq_answers
                flash(f"You selected option(s) {', '.join(selected_answers)}.", "info")
            return redirect(url_for('mcq_summary'))

        else:
            flash("Please select at least one option or use skip.", "warning")

    return render_template('mcq_solve.html', mcq=mcq, total=total, index=index, mcq_status=mcq_status, mcq_answers=mcq_answers, mcq_ids=mcq_ids)


@app.route('/mcq_summary', methods=['GET', 'POST'])
def mcq_summary():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = User.query.get(user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    from sqlalchemy import asc
    mcqs = db.session.query(MCQ).join(batch_mcq, (batch_mcq.c.mcq_id == MCQ.id)).filter(batch_mcq.c.batch_id == batch.id).order_by(asc(batch_mcq.c.order)).all()
    total = len(mcqs)

    # Use session keys consistent with mcq_solve_user
    mcq_status = session.get('mcq_status')
    if not isinstance(mcq_status, list) or len(mcq_status) != total:
        mcq_status = ['unanswered'] * total

    answered = mcq_status.count('answered')
    skipped = mcq_status.count('skipped')
    review = mcq_status.count('review')
    unanswered = mcq_status.count('unanswered')

    if request.method == 'POST':
        if 'submit' in request.form:
            flash("MCQ test submitted successfully.", "success")
            # Clear session data after submission
            session.pop('mcq_status', None)
            session.pop('mcq_answers', None)
            session.pop('mcq_ids', None)
            session.pop('last_mcq_index', None)
            return redirect(url_for('start_test'))
        elif 'go_back' in request.form:
            last_index = session.get('last_mcq_index', 0)
            # Redirect back to the last MCQ solve page
            return redirect(url_for('mcq_solve_user', index=last_index))

    return render_template('mcq_summary.html', answered=answered, skipped=skipped, review=review, unanswered=unanswered, mcq_status=mcq_status, total=total)

@app.route('/add_question', methods=['GET', 'POST'])
def add_question():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batches = Batch.query.all()

    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        test_case_input = request.form.get('test_case_input')
        test_case_output = request.form.get('test_case_output')
        hidden_input = request.form.get('hidden_input')
        hidden_output = request.form.get('hidden_output')
        marks = request.form.get('marks', type=int)
        selected_batch_ids = request.form.get('selectedBatchIds', '')

        if not all([title, description, test_case_input, test_case_output, hidden_input, hidden_output, marks is not None]):
            flash("Please fill all required fields.", "danger")
            return render_template('add_question.html', batches=batches)

        new_question = CodingQuestion(
            title=title,
            description=description,
            test_case_input=test_case_input,
            test_case_output=test_case_output,
            hidden_input=hidden_input,
            hidden_output=hidden_output,
            marks=marks
        )

        if selected_batch_ids:
            batch_ids = [int(bid) for bid in selected_batch_ids.split(',') if bid]
            for bid in batch_ids:
                batch = db.session.get(Batch, bid)
                if batch:
                    new_question.batches.append(batch)

        db.session.add(new_question)
        db.session.commit()
        flash("Coding question added successfully.", "success")
        return redirect(url_for('admin_dashboard'))

    return render_template('add_question.html', batches=batches)

@app.route('/add_mcq', methods=['GET', 'POST'])
def add_mcq():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batches = Batch.query.all()

    if request.method == 'POST':
        question = request.form.get('question')
        option_a = request.form.get('option_a')
        option_b = request.form.get('option_b')
        option_c = request.form.get('option_c')
        option_d = request.form.get('option_d')
        answers = request.form.getlist('answer')
        marks = request.form.get('marks', type=int)
        selected_batch_ids = request.form.get('selectedBatchIds', '')

        if not all([question, option_a, option_b, option_c, option_d, answers, marks is not None]):
            flash("Please fill all required fields.", "danger")
            return render_template('add_mcq.html', batches=batches)

        answer_str = ','.join(answers)

        new_mcq = MCQ(
            question=question,
            option_a=option_a,
            option_b=option_b,
            option_c=option_c,
            option_d=option_d,
            answer=answer_str,
            marks=marks
        )

        if selected_batch_ids:
            batch_ids = [int(bid) for bid in selected_batch_ids.split(',') if bid]
            for bid in batch_ids:
                batch = db.session.get(Batch, bid)
                if batch:
                    new_mcq.batches.append(batch)

        db.session.add(new_mcq)
        db.session.commit()
        flash("MCQ added successfully.", "success")
        return redirect(url_for('admin_dashboard'))

    return render_template('add_mcq.html', batches=batches)

@app.route('/assign_batch')
def assign_batch():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    users = User.query.filter_by(role='user').all()

    return render_template('assign_batch.html', users=users)

@app.route('/assign_questions_to_batch/<int:batch_id>', methods=['GET', 'POST'])
def assign_questions_to_batch(batch_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batch = Batch.query.get_or_404(batch_id)

    all_coding_questions = CodingQuestion.query.all()
    all_mcqs = MCQ.query.all()

    assigned_coding_question_ids = {cq.id for cq in batch.coding_questions}
    assigned_mcq_ids = {mcq.id for mcq in batch.mcqs}

    if request.method == 'POST':
        selected_coding_ids = request.form.getlist('coding_question_ids')
        selected_mcq_ids = request.form.getlist('mcq_ids')

        batch.coding_questions = []
        batch.mcqs = []

        for cid in selected_coding_ids:
            cq = db.session.get(CodingQuestion, int(cid))
            if cq:
                batch.coding_questions.append(cq)

        for mid in selected_mcq_ids:
            mcq = db.session.get(MCQ, int(mid))
            if mcq:
                batch.mcqs.append(mcq)

        db.session.commit()
        flash(f"Questions assigned to batch '{batch.name}' successfully.", "success")
        return redirect(url_for('assign_questions_to_batch', batch_id=batch.id))

    # Separate selected and unselected coding questions
    selected_coding_questions = [cq for cq in all_coding_questions if cq.id in assigned_coding_question_ids]
    unselected_coding_questions = [cq for cq in all_coding_questions if cq.id not in assigned_coding_question_ids]

    # Separate selected and unselected MCQs
    selected_mcqs = [mcq for mcq in all_mcqs if mcq.id in assigned_mcq_ids]
    unselected_mcqs = [mcq for mcq in all_mcqs if mcq.id not in assigned_mcq_ids]

    return render_template('assign_questions_to_batch.html',
                           batch=batch,
                           all_coding_questions=all_coding_questions,
                           all_mcqs=all_mcqs,
                           assigned_coding_question_ids=assigned_coding_question_ids,
                           assigned_mcq_ids=assigned_mcq_ids)

@app.route('/assign_user/<int:user_id>', methods=['GET', 'POST'])
def assign_user(user_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    user = get_or_404(User, user_id)
    batches = Batch.query.all()

    if request.method == 'POST':
        batch_id = request.form.get('batch_id', type=int)
        if batch_id:
            batch = db.session.get(Batch, batch_id)
            if batch:
                user.batch_id = batch_id
                db.session.commit()
                flash(f"User '{user.name}' assigned to batch '{batch.name}' successfully.", "success")
                return redirect(url_for('assign_batch'))
            else:
                flash("Selected batch does not exist.", "danger")
        else:
            flash("Please select a batch.", "warning")

    return render_template('assign_user.html', user=user, batches=batches)

@app.route('/batch_action', methods=['POST'])
def batch_action():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    action = request.form.get('batch_action')
    if action == 'create':
        return redirect(url_for('create_batch'))
    elif action == 'assign':
        return redirect(url_for('assign_batch'))
    else:
        flash("Invalid batch action selected.", "danger")
        return redirect(url_for('admin_dashboard'))

@app.route('/edit_question/<int:id>', methods=['GET', 'POST'])
def edit_question(id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    question = CodingQuestion.query.get_or_404(id)
    batches = Batch.query.all()

    if request.method == 'POST':
        question.title = request.form.get('title')
        question.description = request.form.get('description')
        question.test_case_input = request.form.get('test_case_input')
        question.test_case_output = request.form.get('test_case_output')
        question.hidden_input = request.form.get('hidden_input')
        question.hidden_output = request.form.get('hidden_output')
        question.marks = request.form.get('marks', type=int)

        selected_batch_ids = request.form.get('selectedBatchIds', '')
        question.batches = []
        if selected_batch_ids:
            batch_ids = [int(bid) for bid in selected_batch_ids.split(',') if bid]
            for bid in batch_ids:
                batch = Batch.query.get(bid)
                if batch:
                    question.batches.append(batch)

        db.session.commit()
        flash("Coding question updated successfully.", "success")
        return redirect(url_for('admin_dashboard'))

    return render_template('add_question.html', question=question, batches=batches)

@app.route('/delete_question/<int:id>', methods=['POST'])
def delete_question(id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    question = CodingQuestion.query.get_or_404(id)
    db.session.delete(question)
    db.session.commit()
    flash("Coding question deleted successfully.", "success")
    return redirect(url_for('admin_dashboard'))

@app.route('/edit_mcq/<int:id>', methods=['GET', 'POST'])
def edit_mcq(id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    mcq = MCQ.query.get_or_404(id)
    batches = Batch.query.all()

    if request.method == 'POST':
        mcq.question = request.form.get('question')
        mcq.option_a = request.form.get('option_a')
        mcq.option_b = request.form.get('option_b')
        mcq.option_c = request.form.get('option_c')
        mcq.option_d = request.form.get('option_d')
        answers = request.form.getlist('answer')
        mcq.answer = ','.join(answers)
        mcq.marks = request.form.get('marks', type=int)

        selected_batch_ids = request.form.get('selectedBatchIds', '')
        mcq.batches = []
        if selected_batch_ids:
            batch_ids = [int(bid) for bid in selected_batch_ids.split(',') if bid]
            for bid in batch_ids:
                batch = Batch.query.get(bid)
                if batch:
                    mcq.batches.append(batch)

        db.session.commit()
        flash("MCQ updated successfully.", "success")
        return redirect(url_for('admin_dashboard'))

    return render_template('add_mcq.html', mcq=mcq, batches=batches)

@app.route('/delete_mcq/<int:id>', methods=['POST'])
def delete_mcq(id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    mcq = MCQ.query.get_or_404(id)
    db.session.delete(mcq)
    db.session.commit()
    flash("MCQ deleted successfully.", "success")
    return redirect(url_for('admin_dashboard'))

@app.route('/logout')
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for('login'))

@app.route('/update_batch_timings', methods=['POST'])
def update_batch_timings():
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('login'))

    batch_id = request.form.get('batch_id', type=int)
    if not batch_id:
        flash("Batch ID is required.", 'warning')
        return redirect(url_for('admin_dashboard'))

    batch = Batch.query.get_or_404(batch_id)

    start_date = request.form.get('start_date')
    start_time = request.form.get('start_time')
    start_ampm = request.form.get('start_ampm')
    end_date = request.form.get('end_date')
    end_time = request.form.get('end_time')
    end_ampm = request.form.get('end_ampm')

    from datetime import datetime

    try:
        if start_date and start_time and start_ampm:
            sh, sm = convert_to_24h(start_time, start_ampm)
            batch.test_start_time = datetime.strptime(start_date, '%Y-%m-%d').replace(hour=sh, minute=sm)
        else:
            batch.test_start_time = None

        if end_date and end_time and end_ampm:
            eh, em = convert_to_24h(end_time, end_ampm)
            batch.test_end_time = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=eh, minute=em)
        else:
            batch.test_end_time = None

        db.session.commit()
        flash("Batch timings updated successfully!", 'success')
    except Exception as e:
        flash(f"Error updating timings: {str(e)}", 'danger')

    return redirect(url_for('assign_batch_timings', batch_id=batch_id))


@app.route('/start_test_auto', methods=['POST'])
def start_test_auto():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    user = User.query.get(user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    # Get all MCQs and coding questions assigned to batch
    mcqs = list(batch.mcqs) if batch.mcqs else []
    coding_questions = list(batch.coding_questions) if batch.coding_questions else []

    session['auto_mcq_ids'] = [mcq.id for mcq in mcqs]
    session['auto_coding_ids'] = [cq.id for cq in coding_questions]

    session['auto_mcq_status'] = ['unanswered'] * len(session['auto_mcq_ids'])
    session['auto_coding_status'] = ['unanswered'] * len(session['auto_coding_ids'])

    session['auto_mcq_answers'] = [None] * len(session['auto_mcq_ids'])
    session['auto_coding_answers'] = [None] * len(session['auto_coding_ids'])

    # Start with first MCQ if any, else first coding question
    if session['auto_mcq_ids']:
        return redirect(url_for('mcq_solve_user', index=0))
    elif session['auto_coding_ids']:
        return redirect(url_for('coding_solve', index=0))
    else:
        flash("No questions assigned to your batch.", "warning")
        return redirect(url_for('user_dashboard'))

@app.route('/solve_auto_mcq/<int:index>', methods=['GET', 'POST'])
def solve_auto_mcq(index):
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    mcq_ids = session.get('auto_mcq_ids', [])
    if index < 0 or index >= len(mcq_ids):
        return redirect(url_for('user_dashboard'))

    mcq_status = session.get('auto_mcq_status', [])
    mcq_answers = session.get('auto_mcq_answers', [])

    mcq = db.session.get(MCQ, mcq_ids[index])

    if request.method == 'POST':
        if 'skip' in request.form:
            mcq_status[index] = 'skipped'
            mcq_answers[index] = None
        else:
            answer = request.form.getlist('answer')
            if len(answer) == 1:
                answer = answer[0]
            mcq_answers[index] = answer
            mcq_status[index] = 'answered'
        session['auto_mcq_status'] = mcq_status
        session['auto_mcq_answers'] = mcq_answers

        next_index = index + 1
        if next_index < len(mcq_ids):
            return redirect(url_for('solve_auto_mcq', index=next_index))
        else:
            if session.get('auto_coding_ids'):
                return redirect(url_for('solve_auto_coding', index=0))
            else:
                flash("Test completed. Thank you!", "success")
                return redirect(url_for('user_dashboard'))

    return render_template('mcq_solve.html', mcq=mcq, index=index, total=len(mcq_ids),
                           mcq_status=mcq_status, mcq_answers=mcq_answers)

@app.route('/solve_auto_coding/<int:index>', methods=['GET', 'POST'])
def solve_auto_coding(index):
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    coding_ids = session.get('auto_coding_ids', [])
    if index < 0 or index >= len(coding_ids):
        return redirect(url_for('user_dashboard'))

    coding_status = session.get('auto_coding_status', [])
    coding_answers = session.get('auto_coding_answers', [])

    question = db.session.get(CodingQuestion, coding_ids[index])

    if request.method == 'POST':
        if 'skip' in request.form:
            coding_status[index] = 'skipped'
            coding_answers[index] = None
        else:
            code = request.form.get('code')
            language = request.form.get('language')
            coding_answers[index] = code
            coding_status[index] = 'answered'
        session['auto_coding_status'] = coding_status
        session['auto_coding_answers'] = coding_answers

        next_index = index + 1
        if next_index < len(coding_ids):
            return redirect(url_for('solve_auto_coding', index=next_index))
        else:
            flash("Test completed. Thank you!", "success")
            return redirect(url_for('user_dashboard'))

    return render_template('solve_question.html', question=question, index=index, total=len(coding_ids),
                           coding_status=coding_status, coding_answers=coding_answers)


import subprocess
import json

def run_code_for_question(code, language, question):
    import sys
    if language != 'python':
        return {
            'success': False,
            'error': 'Only Python language is supported currently'
        }

    try:
        def wrap_code(user_code, input_str):
            wrapped = f"""
import sys
import io

sys.stdin = io.StringIO({input_str!r})

{user_code}
"""
            return wrapped

        input_visible = question.test_case_input.strip() if question and question.test_case_input else ''
        input_hidden = question.hidden_input.strip() if question and question.hidden_input else ''

        wrapped_code_visible = wrap_code(code, input_visible)
        wrapped_code_hidden = wrap_code(code, input_hidden) if input_hidden else None

        proc_visible = subprocess.run([sys.executable, "-c", wrapped_code_visible],
                                     stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE,
                                     timeout=5)

        user_output_visible = proc_visible.stdout.decode('utf-8')
        error_output_visible = proc_visible.stderr.decode('utf-8').strip()

        expected_output_visible = question.test_case_output or ''

        def normalize_output(output):
            lines = output.strip().splitlines()
            normalized_lines = [line.strip() for line in lines if line.strip() != '']
            return '\n'.join(normalized_lines)

        passed_visible = (normalize_output(user_output_visible) == normalize_output(expected_output_visible)) and (proc_visible.returncode == 0)

        passed_hidden = True
        error_output_hidden = ''
        user_output_hidden = ''
        expected_output_hidden = ''

        if wrapped_code_hidden:
            proc_hidden = subprocess.run([sys.executable, "-c", wrapped_code_hidden],
                                        stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE,
                                        timeout=5)

            user_output_hidden = proc_hidden.stdout.decode('utf-8')
            error_output_hidden = proc_hidden.stderr.decode('utf-8').strip()
            expected_output_hidden = question.hidden_output or ''
            passed_hidden = (normalize_output(user_output_hidden) == normalize_output(expected_output_hidden)) and (proc_hidden.returncode == 0)

        passed_all = passed_visible and passed_hidden
        message = "All test cases passed!" if passed_all else "Some test cases failed."

        return {
            'success': True,
            'passed': passed_all,
            'message': message,
            'expected_output_visible': expected_output_visible,
            'user_output_visible': user_output_visible,
            'expected_output_hidden': expected_output_hidden,
            'user_output_hidden': user_output_hidden,
            'error': error_output_visible or error_output_hidden
        }

    except subprocess.TimeoutExpired:
        return {'success': False, 'error': 'Code execution timed out'}
    except Exception as e:
        return {'success': False, 'error': str(e)}

@app.route('/run_code/<int:question_id>', methods=['POST'])
def run_code(question_id):
    if 'role' not in session or session['role'] != 'user':
        return json.dumps({'success': False, 'error': 'Unauthorized'}), 401, {'Content-Type':'application/json'}

    question = CodingQuestion.query.get_or_404(question_id)
    data = request.get_json()
    code = data.get('code')
    language = data.get('language')

    if not code or not language:
        return json.dumps({'success': False, 'error': 'Code and language are required'}), 400, {'Content-Type':'application/json'}

    result = run_code_for_question(code, language, question)

    return json.dumps(result), 200, {'Content-Type':'application/json'}


@app.route('/results')
def results():
    if 'role' not in session or session['role'] != 'user':
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    from datetime import datetime

    user_id = session.get('user_id')
    user = db.session.get(User, user_id) if user_id else None

    if not user:
        flash("User not found.", "warning")
        return redirect(url_for('login'))

    now = datetime.utcnow()

    current_batch = user.batch if user else None

    # Get all previous ended batches excluding current batch
    previous_batches = Batch.query.filter(
        Batch.id != current_batch.id if current_batch else True,
        Batch.test_end_time != None,
        Batch.test_end_time < now
    ).order_by(Batch.test_end_time.desc()).all()

    # Include current batch if ended
    batches_to_check = []
    if current_batch and current_batch.test_end_time and current_batch.test_end_time < now:
        batches_to_check.append(current_batch)
    batches_to_check.extend(previous_batches)

    # For each batch, get the user's results per batch_test_timing and rank
    batch_results = []
    for batch in batches_to_check:
        # Get all batch test timings for the batch
        test_timings = BatchTestTiming.query.filter_by(batch_id=batch.id).order_by(BatchTestTiming.test_start_time.desc()).all()
        if not test_timings:
            # If no test timings, fallback to batch level result
            user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id).first()
            missed = False
            if not user_result and batch.test_end_time and batch.test_end_time < now:
                missed = True
            if user_result:
                all_results = UserResult.query.filter_by(batch_id=batch.id).order_by(UserResult.total_marks.desc()).all()
                rank = 1
                for res in all_results:
                    if res.user_id == user_id:
                        break
                    rank += 1
                batch_results.append({
                    'batch': batch,
                    'batch_test_timing': None,
                    'total_marks': user_result.total_marks,
                    'rank': rank,
                    'total_users': len(all_results),
                    'missed': False
                })
            else:
                batch_results.append({
                    'batch': batch,
                    'batch_test_timing': None,
                    'total_marks': None,
                    'rank': None,
                    'total_users': None,
                    'missed': missed
                })
        else:
            # For each test timing, get user result and rank
            for timing in test_timings:
                user_result = UserResult.query.filter_by(user_id=user_id, batch_id=batch.id, batch_test_timing_id=timing.id).first()
                missed = False
                if not user_result and timing.test_end_time < now:
                    missed = True
                if user_result:
                    all_results = UserResult.query.filter_by(batch_id=batch.id, batch_test_timing_id=timing.id).order_by(UserResult.total_marks.desc()).all()
                    rank = 1
                    for res in all_results:
                        if res.user_id == user_id:
                            break
                        rank += 1
                    batch_results.append({
                        'batch': batch,
                        'batch_test_timing': timing,
                        'total_marks': user_result.total_marks,
                        'rank': rank,
                        'total_users': len(all_results),
                        'missed': False
                    })
                else:
                    batch_results.append({
                        'batch': batch,
                        'batch_test_timing': timing,
                        'total_marks': None,
                        'rank': None,
                        'total_users': None,
                        'missed': missed
                    })

    return render_template('results_list.html', batch_results=batch_results, user=user)



if __name__ == '__main__':
    app.run(debug=True)