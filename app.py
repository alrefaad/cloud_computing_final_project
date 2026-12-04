import os
import re
import secrets
from functools import wraps
from math import isfinite

from flask import Flask, abort, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from analytics import getBasketAnalysis, getChurnAnalysis, getDashboard
from data_utils import COLUMNS, readData
from database import getAzureEngine, loadSettings
import azure_database
from sqlalchemy.exc import SQLAlchemyError
from forecast import getForecast

loadSettings()
cloud_mode = os.getenv('RETAIL_CLOUD') == '1'
secret_key = os.getenv('SECRET_KEY')
if not secret_key:
    raise RuntimeError('Set SECRET_KEY before starting the app.')

app = Flask(__name__)
app.config.update(
    SECRET_KEY=secret_key,
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=cloud_mode,
)

class AzureUnavailable(Exception):
    pass

def azureOperation(operation, *args):
    try:
        return operation(getAzureEngine(), *args)
    except (SQLAlchemyError, ValueError) as error:
        raise AzureUnavailable from error

@app.errorhandler(AzureUnavailable)
def azureUnavailable(error):
    app.logger.error('Azure SQL operation failed: %s', type(error.__cause__).__name__)
    return render_template('data_error.html', message='Azure SQL is unavailable. Check the connection settings and database initialization.'), 503

@app.context_processor
def formToken():
    if 'form_token' not in session:
        session['form_token'] = secrets.token_hex(32)
    return {'form_token': session['form_token']}

@app.before_request
def checkFormToken():
    if request.method == 'POST':
        expected = session.get('form_token')
        if not expected or not secrets.compare_digest(expected.encode(), request.form.get('form_token', '').encode()):
            abort(400)

def loginRequired(view):
    @wraps(view)
    def guarded(*args, **kwargs):
        if 'username' not in session:
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return guarded

def getRetailData():
    return azureOperation(azure_database.getRetailData)

@app.get('/')
def home():
    return render_template('home.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'GET':
        return render_template('register.html')
    username = request.form.get('username', '').strip().lower()
    email = request.form.get('email', '').strip()
    password = request.form.get('password', '')
    form_values = {'username': username, 'email': email}
    if not 3 <= len(username) <= 64 or not 8 <= len(password) <= 128:
        return render_template('register.html', **form_values, error='Use a username of 3–64 characters and a password of 8–128 characters.'), 400
    if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        return render_template('register.html', **form_values, error='Enter a valid email address.'), 400
    password_hash = generate_password_hash(password)
    created = azureOperation(azure_database.createUser, username, password_hash, email)
    if not created:
        return render_template('register.html', **form_values, error='That username is already registered.'), 409
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        return render_template('login.html')
    username = request.form.get('username', '').strip().lower()
    password = request.form.get('password', '')
    password_hash = azureOperation(azure_database.getPasswordHash, username)
    if not password_hash or len(password) > 128 or not check_password_hash(password_hash, password):
        return render_template('login.html', error='Invalid username or password.'), 401
    session.clear()
    session['username'] = username
    return redirect(url_for('home'))

@app.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('home'))

@app.route('/upload', methods=['GET', 'POST'])
@loginRequired
def upload():
    if request.method == 'GET':
        return render_template('upload.html')
    table = request.form.get('table', '')
    file = request.files.get('file')
    if table not in COLUMNS or not file or not file.filename.lower().endswith('.csv'):
        return render_template('upload.html', error='Choose a retail table and CSV file.'), 400
    try:
        uploaded = readData(file.stream, table)
        if table == 'transactions' and not uploaded['SPEND'].map(isfinite).all():
            raise ValueError('Invalid spending value.')
    except (ValueError, TypeError, OverflowError):
        return render_template('upload.html', error='The CSV contains invalid values or duplicate keys.'), 400
    if uploaded.empty:
        return render_template('upload.html', error='The CSV contains no eligible records.'), 400
    problem = azureOperation(azure_database.uploadRows, table, uploaded)
    if problem:
        message, status = problem
        return render_template('upload.html', error=message), status
    return render_template('upload.html', uploaded_count=len(uploaded), uploaded_table=table)

@app.errorhandler(413)
def uploadTooLarge(error):
    return render_template('upload.html', error='Choose a CSV smaller than 10 MB.'), 413

@app.get('/search')
@loginRequired
def search():
    household = request.args.get('household', '10').strip()
    if not household:
        return render_template('search.html', household=household)
    if not household.isascii() or not household.isdecimal() or len(household) > 19 or int(household) > 2**63 - 1:
        return render_template('search.html', household=household, error='Enter a valid numeric household ID.'), 400
    df = getRetailData()
    columns = ['HSHD_NUM', 'BASKET_NUM', 'PURCHASE_DATE', 'PRODUCT_NUM', 'DEPARTMENT', 'COMMODITY', 'UNITS', 'SPEND']
    matches = df.loc[df['HSHD_NUM'].eq(int(household)), columns].sort_values(columns[:6])
    page_size = 100
    page_count = max(1, (len(matches) + page_size - 1) // page_size)
    page = min(max(request.args.get('page', 1, type=int), 1), page_count)
    offset = (page - 1) * page_size
    rows = matches.iloc[offset:offset + page_size].to_dict('records')
    return render_template('search.html', household=household, rows=rows, count=len(matches), page=page, page_count=page_count)

@app.get('/dashboard')
@loginRequired
def dashboard():
    filters = {key: request.args.get(key, '').strip() for key in ('year', 'month', 'region', 'department')}
    for key, maximum in (('year', 9999), ('month', 12)):
        value = filters[key]
        if value and (not value.isascii() or not value.isdecimal() or len(value) > 4 or not 1 <= int(value) <= maximum):
            return render_template('data_error.html', message=f'Choose a valid {key}.'), 400
        if value:
            filters[key] = str(int(value))
    return render_template('dashboard.html', **getDashboard(getRetailData(), filters))

@app.get('/basket')
@loginRequired
def basket():
    return render_template('basket.html', **getBasketAnalysis(getRetailData()))

@app.get('/churn')
@loginRequired
def churn():
    df = getRetailData()
    if not {2018, 2019}.issubset(df['YEAR']):
        return render_template('data_error.html', message='Churn analysis requires transactions from 2018 and 2019.'), 422
    return render_template('churn.html', **getChurnAnalysis(df))

@app.get('/forecast')
@loginRequired
def forecast():
    df = getRetailData()
    try:
        context = getForecast(df)
    except ValueError:
        return render_template('data_error.html', message='Forecasting requires transactions that match weather records in 2018 and 2019.'), 422
    return render_template('forecast.html', **context)

if __name__ == '__main__':
    app.run()