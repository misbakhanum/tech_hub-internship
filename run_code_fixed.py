import subprocess
import os
import sys
import time
from flask import request, session, jsonify
from ncet.app import app, CodingQuestion
from ncet.models import db, CodeSubmission
from datetime import datetime

def normalize_output(output):
    if output is None:
        return ''
    output = output.replace('\r\n', '\n').replace('\r', '\n').strip()
    lines = output.split('\n')
    normalized_lines = [line.strip() for line in lines if line.strip() != '']
    return '\n'.join(normalized_lines)

def run_test_case(code_str, input_str):
    max_retries = 3
    for attempt in range(max_retries):
        proc = None
        try:
            proc = subprocess.Popen(
                [sys.executable, "-c", code_str],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            stdout, stderr = proc.communicate(input=input_str.encode('utf-8'), timeout=5)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            proc.wait()
            return stdout.decode('utf-8'), stderr.decode('utf-8').strip(), proc.returncode
        except PermissionError as e:
            if attempt < max_retries - 1:
                time.sleep(0.1)
            else:
                raise e
        except subprocess.TimeoutExpired:
            if proc:
                proc.kill()
                stdout, stderr = proc.communicate()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()
                proc.wait()
            return stdout.decode('utf-8'), stderr.decode('utf-8').strip(), proc.returncode if proc else 1
        finally:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1)
            if proc and proc.stdout and not proc.stdout.closed:
                proc.stdout.close()
            if proc and proc.stderr and not proc.stderr.closed:
                proc.stderr.close()

@app.route('/run_code/<int:question_id>', methods=['POST'])
def run_code(question_id):
    if 'role' not in session or session['role'] != 'user':
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    question = CodingQuestion.query.get_or_404(question_id)
    data = request.get_json()
    code = data.get('code')
    language = data.get('language')

    if not code or not language:
        return jsonify({'success': False, 'error': 'Code and language are required'}), 400

    if language != 'python':
        return jsonify({'success': False, 'error': 'Only Python language is supported currently'}), 400

    def wrap_code(user_code, input_str):
        wrapped = f"""
import sys
import io

sys.stdin = io.StringIO({input_str!r})

{user_code}
"""
        return wrapped

    input_visible = question.test_case_input.strip() if question.test_case_input else ''
    input_hidden = question.hidden_input.strip() if question.hidden_input else ''

    wrapped_code_visible = wrap_code(code, input_visible)
    wrapped_code_hidden = wrap_code(code, input_hidden) if input_hidden else None

    user_output_visible, error_output_visible, returncode_visible = run_test_case(wrapped_code_visible, input_visible)
    expected_output_visible = question.test_case_output or ''
    passed_visible = (normalize_output(user_output_visible) == normalize_output(expected_output_visible)) and (returncode_visible == 0)

    if wrapped_code_hidden:
        user_output_hidden, error_output_hidden, returncode_hidden = run_test_case(wrapped_code_hidden, input_hidden)
        expected_output_hidden = question.hidden_output or ''
        passed_hidden = (normalize_output(user_output_hidden) == normalize_output(expected_output_hidden)) and (returncode_hidden == 0)
    else:
        user_output_hidden = ''
        error_output_hidden = ''
        passed_hidden = True

    passed_all = passed_visible and passed_hidden
    message = "All test cases passed!" if passed_all else "Some test cases failed."

    submission = CodeSubmission(
        user_id=session.get('user_id'),
        question_id=question_id,
        code=code,
        language=language,
        output_visible=user_output_visible,
        output_hidden=user_output_hidden,
        error=error_output_visible or error_output_hidden,
        passed_visible=passed_visible,
        passed_hidden=passed_hidden,
        timestamp=datetime.utcnow()
    )
    db.session.add(submission)
    db.session.commit()

    return jsonify({
        'success': True,
        'passed': passed_all,
        'passed_visible': passed_visible,
        'passed_hidden': passed_hidden,
        'message': message,
        'expected_output_visible': expected_output_visible,
        'user_output_visible': user_output_visible,
        'expected_output_hidden': expected_output_hidden,
        'user_output_hidden': user_output_hidden if user_output_hidden else "No output",
        'error': error_output_visible or error_output_hidden
    }), 200

@app.route('/coding_solve/<int:index>', methods=['GET', 'POST'])
def coding_solve(index):
    """
    Handles displaying a coding question and processing user actions (submit, skip, prev, next).
    """
    # Authorization check
    if 'role' not in session or session['role'] != 'user':
        from flask import flash, redirect, url_for
        flash("Please log in as user.", 'warning')
        return redirect(url_for('login'))

    user_id = session.get('user_id')
    from ncet.models import db, User
    user = db.session.get(User, user_id) if user_id else None
    batch = user.batch if user else None

    if not batch:
        from flask import flash, redirect, url_for
        flash("No batch assigned to user.", "warning")
        return redirect(url_for('user_dashboard'))

    coding_questions = batch.coding_questions
    total = len(coding_questions)

    # Validate question index
    if index < 0 or index >= total:
        from flask import flash, redirect, url_for
        flash("Invalid question index.", "warning")
        return redirect(url_for('coding_solve', index=0))

    question = coding_questions[index]

    # Initialize session data for coding status and answers if starting fresh
    if index == 0:
        session['coding_status'] = ['unanswered'] * total
        session['coding_answers'] = [None] * total

    coding_status = session.get('coding_status', ['unanswered'] * total)
    coding_answers = session.get('coding_answers', [None] * total)

    result = None # Placeholder for result object (e.g., from a submission)

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'skip':
            coding_status[index] = 'skipped'
            session['coding_status'] = coding_status
            # Redirect to next question or summary
            if index + 1 < total:
                from flask import redirect, url_for
                return redirect(url_for('coding_solve', index=index + 1))
            else:
                from flask import redirect, url_for
                return redirect(url_for('start_test'))
        elif action == 'prev':
            if index > 0:
                from flask import redirect, url_for
                return redirect(url_for('coding_solve', index=index - 1))
            else:
                from flask import flash
                flash("This is the first question.", "info")
        elif action == 'next':
            if index + 1 < total:
                from flask import redirect, url_for
                return redirect(url_for('coding_solve', index=index + 1))
            else:
                from flask import flash
                flash("This is the last question.", "info")
        else: # This block handles the 'Submit' action
            code = request.form.get('code')
            language = request.form.get('language')
            if code and language:
                coding_status[index] = 'answered'
                coding_answers[index] = code
                session['coding_status'] = coding_status
                session['coding_answers'] = coding_answers
                from flask import flash
                flash("Code submitted successfully.", "success")
                # Placeholder for result object after submission (this would be where
                # the actual grading/evaluation logic would go if different from 'run_code')
                result = {
                    'passed': True, # This should be determined by actual test results upon submission
                    'message': 'All test cases passed!',
                    'obtained_marks': question.marks,
                    'total_marks': question.marks
                }
                # Redirect to next question or summary
                if index + 1 < total:
                    from flask import redirect, url_for
                    return redirect(url_for('coding_solve', index=index + 1))
                else:
                    from flask import redirect, url_for
                    return redirect(url_for('start_test'))
            else:
                from flask import flash
                flash("Please provide code and select language.", "warning")

    # Render the solve_question.html template with relevant data
    return app.jinja_env.get_or_select_template('solve_question.html').render(
        question=question, result=result, total=total, index=index, coding_status=coding_status
    )
