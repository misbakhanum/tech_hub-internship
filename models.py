from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Association table for Batch and MCQ with order column
batch_mcq = db.Table(
    'batch_mcq',
    db.Column('batch_id', db.Integer, db.ForeignKey('batch.id'), primary_key=True),
    db.Column('mcq_id', db.Integer, db.ForeignKey('mcq.id'), primary_key=True),
    db.Column('order', db.Integer, nullable=True)
)

# Association table for Batch and CodingQuestion
batch_coding_question = db.Table(
    'batch_coding_question',
    db.Column('batch_id', db.Integer, db.ForeignKey('batch.id'), primary_key=True),
    db.Column('coding_question_id', db.Integer, db.ForeignKey('coding_question.id'), primary_key=True)
)

class User(db.Model):
    __tablename__ = 'user'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(128), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    department = db.Column(db.String(100))
    semester = db.Column(db.String(20))
    usn = db.Column(db.String(50))
    batch_id = db.Column(db.Integer, db.ForeignKey('batch.id'))
    batch = db.relationship('Batch', back_populates='users')

class Batch(db.Model):
    __tablename__ = 'batch'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    test_title = db.Column(db.String(255))
    test_start_time = db.Column(db.DateTime)
    test_end_time = db.Column(db.DateTime)
    mcq_start_time = db.Column(db.DateTime)
    mcq_end_time = db.Column(db.DateTime)
    coding_start_time = db.Column(db.DateTime)
    coding_end_time = db.Column(db.DateTime)
    batch_mcq_version = db.Column(db.Integer, default=0)

    users = db.relationship('User', back_populates='batch')
    mcqs = db.relationship('MCQ', secondary=batch_mcq, back_populates='batches')
    coding_questions = db.relationship('CodingQuestion', secondary=batch_coding_question, back_populates='batches')
    test_timings = db.relationship('BatchTestTiming', back_populates='batch')

class MCQ(db.Model):
    __tablename__ = 'mcq'
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.String(255))
    option_b = db.Column(db.String(255))
    option_c = db.Column(db.String(255))
    option_d = db.Column(db.String(255))
    answer = db.Column(db.String(20))  # Comma separated labels like 'a,b'
    marks = db.Column(db.Integer, default=1)

    batches = db.relationship('Batch', secondary=batch_mcq, back_populates='mcqs')

class CodingQuestion(db.Model):
    __tablename__ = 'coding_question'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    test_case_input = db.Column(db.Text)
    test_case_output = db.Column(db.Text)
    hidden_input = db.Column(db.Text)
    hidden_output = db.Column(db.Text)
    marks = db.Column(db.Integer, default=1)

    batches = db.relationship('Batch', secondary=batch_coding_question, back_populates='coding_questions')

class UserResult(db.Model):
    __tablename__ = 'user_result'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey('batch.id'), nullable=False)
    batch_test_timing_id = db.Column(db.Integer, db.ForeignKey('batch_test_timing.id'), nullable=True)
    total_marks = db.Column(db.Integer, default=0)
    timestamp = db.Column(db.DateTime)

    user = db.relationship('User')
    batch = db.relationship('Batch')
    batch_test_timing = db.relationship('BatchTestTiming')

class BatchTestTiming(db.Model):
    __tablename__ = 'batch_test_timing'
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey('batch.id'), nullable=False)
    test_title = db.Column(db.String(255))
    test_start_time = db.Column(db.DateTime)
    test_end_time = db.Column(db.DateTime)

    batch = db.relationship('Batch', back_populates='test_timings')

# New model for storing code submissions and their results
class CodeSubmission(db.Model):
    __tablename__ = 'code_submission'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('coding_question.id'), nullable=False)
    code = db.Column(db.Text, nullable=False)
    language = db.Column(db.String(20), nullable=False)
    output_visible = db.Column(db.Text)
    output_hidden = db.Column(db.Text)
    error = db.Column(db.Text)
    passed_visible = db.Column(db.Boolean, default=False)
    passed_hidden = db.Column(db.Boolean, default=False)
    timestamp = db.Column(db.DateTime)

    user = db.relationship('User')
    question = db.relationship('CodingQuestion')
