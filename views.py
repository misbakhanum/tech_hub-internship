# Continuing from previous views.py content

from flask import render_template, request, redirect, url_for, session, flash, abort, current_app
from datetime import datetime
from sqlalchemy import asc
from ncet import db
from ncet.models import MCQ, CodingQuestion, User, Batch, UserResult, BatchTestTiming, batch_mcq
from ncet.run_code_fixed import run_code_for_question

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
                    correct_answer_labels = [ans.strip() for ans in mcq.answer.split(',')]
                    correct_answer_texts = set(get_option_text(mcq, label) for label in correct_answer_labels)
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

    return total_marks

@views_bp.route('/create_batch', methods=['GET', 'POST'])
def create_batch():
    if 'role' not in session or session['role'] != 'admin':
        flash("Unauthorized access.", 'danger')
        return redirect(url_for('auth.login'))

    batches = Batch.query.all()

    if request.method == 'POST':
        batch_name = request.form.get('batch_name')
        if batch_name:
            existing_batch = db.session.query(Batch).filter_by(name=batch_name).first()
            if existing_batch:
                flash("Batch name already exists.", "warning")
                return redirect(url_for('views.assign_batch_timings', batch_id=existing_batch.id))
            else:
                new_batch = Batch(name=batch_name)
                db.session.add(new_batch)
                db.session.commit()
                flash(f"Batch '{batch_name}' created successfully.", "success")
                return redirect(url_for('views.create_batch'))
        else:
            flash("Please enter a batch name.", "warning")

    return render_template('create_batch.html', batches=batches)

@views_bp.route('/assign_batch_timings/<int:batch_id>', methods=['GET', 'POST'])
def assign_batch_timings(batch_id):
    if 'role' not in session or session['role'] != 'admin':
        flash("Please log in as admin.", 'warning')
        return redirect(url_for('auth.login'))

    batch = Batch.query.get_or_404(batch_id)

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'done':
            return redirect(url_for('views.admin_dashboard'))
        elif action == 'include_questions':
            return redirect(url_for('views.assign_questions_to_batch', batch_id=batch_id))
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

                if test_start_date and mcq_start_time and mcq_start_ampm:
                    msh, msm = convert_to_24h(mcq_start_time, mcq_start_ampm)
                    batch.mcq_start_time = datetime.strptime(test_start_date, '%Y-%m-%d').replace(hour=msh, minute=msm, second=0, microsecond=0)
                else:
                    batch.mcq_start_time = None

                if test_end_date and mcq_end_time and mcq_end_ampm:
                    meh, mem = convert_to_24h(mcq_end_time, mcq_end_ampm)
                    batch.mcq_end_time = datetime.strptime(test_end_date, '%Y-%m-%d').replace(hour=meh, minute=mem, second=0, microsecond=0)
                else:
                    batch.mcq_end_time = None

                if test_start_date and coding_start_time and coding_start_ampm:
                    csh, csm = convert_to_24h(coding_start_time, coding_start_ampm)
                    batch.coding_start_time = datetime.strptime(test_start_date, '%Y-%m-%d').replace(hour=csh, minute=csm, second=0, microsecond=0)
                else:
                    batch.coding_start_time = None

                if test_end_date and coding_end_time and coding_end_ampm:
                    ceh, cem = convert_to_24h(coding_end_time, coding_end_ampm)
                    batch.coding_end_time = datetime.strptime(test_end_date, '%Y-%m-%d').replace(hour=ceh, minute=cem, second=0, microsecond=0)
                else:
                    batch.coding_end_time = None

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
                    return redirect(url_for('views.assign_batch_timings', batch_id=batch_id))
                else:
                    flash("Test start time and end time must be set to update batch timings.", "warning")
                    return redirect(url_for('views.assign_batch_timings', batch_id=batch_id))
            except Exception as e:
                flash(f"Error updating timings: {str(e)}", 'danger')
                print(f"ERROR: Exception during timing update: {e}")

    return render_template('assign_batch_timings.html', batch=batch)

# Additional routes from app.py should be similarly added here following the same pattern.

# Helper function to get option text from MCQ label
def get_option_text(mcq, label):
    option_map = {
        'a': mcq.option_a[3:].strip() if mcq.option_a and len(mcq.option_a) > 3 else '',
        'b': mcq.option_b[3:].strip() if mcq.option_b and len(mcq.option_b) > 3 else '',
        'c': mcq.option_c[3:].strip() if mcq.option_c and len(mcq.option_c) > 3 else '',
        'd': mcq.option_d[3:].strip() if mcq.option_d and len(mcq.option_d) > 3 else '',
    }
    return option_map.get(label, '')
