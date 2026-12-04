import pandas as pd
from sqlalchemy import BigInteger, Column, Date, Float, ForeignKey, MetaData, Table, Unicode, func, inspect, select
from sqlalchemy.exc import IntegrityError
from data_utils import COLUMNS, joinRetailData

metadata = MetaData()
users = Table(
    'users', metadata,
    Column('username', Unicode(64), primary_key=True),
    Column('password_hash', Unicode(255), nullable=False),
    Column('email', Unicode(254)),
)

households = Table(
    'households', metadata,
    Column('HSHD_NUM', BigInteger, primary_key=True, autoincrement=False),
    *(Column(name, Unicode(255)) for name in COLUMNS['households'][1:]),
)
products = Table(
    'products', metadata,
    Column('PRODUCT_NUM', BigInteger, primary_key=True, autoincrement=False),
    *(Column(name, Unicode(255)) for name in COLUMNS['products'][1:]),
)
transactions = Table(
    'transactions', metadata,
    Column('BASKET_NUM', BigInteger, primary_key=True, autoincrement=False),
    Column('HSHD_NUM', BigInteger, ForeignKey('households.HSHD_NUM'), nullable=False),
    Column('PURCHASE_DATE', Date, nullable=False),
    Column('PRODUCT_NUM', BigInteger, ForeignKey('products.PRODUCT_NUM'), primary_key=True, autoincrement=False),
    Column('SPEND', Float(53), nullable=False),
    Column('UNITS', BigInteger, nullable=False),
    Column('STORE_REGION', Unicode(255), nullable=False),
    Column('WEEK_NUM', BigInteger, nullable=False),
    Column('YEAR', BigInteger, nullable=False),
)
retail_tables = (households, products, transactions)

def createUser(engine, username, password_hash, email):
    try:
        with engine.begin() as connection:
            connection.execute(users.insert().values(username=username, password_hash=password_hash, email=email))
    except IntegrityError as error:
        if getPasswordHash(engine, username) is None:
            raise error
        return False
    return True

def getPasswordHash(engine, username):
    with engine.connect() as connection:
        return connection.scalar(select(users.c.password_hash).where(users.c.username == username))

def getRetailData(engine):
    with engine.connect() as connection:
        tables = {table.name: pd.read_sql(select(table), connection) for table in retail_tables}
    tables['transactions']['PURCHASE_DATE'] = pd.to_datetime(tables['transactions']['PURCHASE_DATE'])
    return joinRetailData(tables)

def insertRows(connection, table, data):
    rows = data.astype(object).where(data.notna(), None)
    if table is transactions:
        rows['PURCHASE_DATE'] = data['PURCHASE_DATE'].dt.date
    for start in range(0, len(rows), 1000):
        connection.execute(table.insert(), rows.iloc[start:start + 1000].to_dict('records'))

def uploadRows(engine, tableName, data):
    table = metadata.tables[tableName]
    try:
        with engine.begin() as connection:
            if table is transactions:
                for dimension, key in ((households, 'HSHD_NUM'), (products, 'PRODUCT_NUM')):
                    known = set(connection.scalars(select(dimension.c[key])))
                    if not set(data[key]).issubset(known):
                        return 'The CSV references unknown households or products.', 400
            insertRows(connection, table, data)
    except IntegrityError:
        return 'The CSV conflicts with existing records.', 409
    return None

def updateSchema(engine):
    metadata.create_all(engine)
    with engine.begin() as connection:
        columns = inspect(connection).get_columns(users.name)
        if not any(column['name'].lower() == 'email' for column in columns):
            connection.exec_driver_sql('ALTER TABLE users ADD email NVARCHAR(254) NULL')

def initializeDatabase(engine, tables):
    joinRetailData(tables)
    updateSchema(engine)
    with engine.begin() as connection:
        if any(connection.scalar(select(func.count()).select_from(table)) for table in retail_tables):
            raise ValueError('Retail tables already contain data. The import leaves existing rows intact.')
        for table in retail_tables:
            insertRows(connection, table, tables[table.name])