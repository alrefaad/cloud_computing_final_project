from pathlib import Path
import pandas as pd

DATA_DIR = Path(__file__).parent / 'data'
COLUMNS = {
    'households': ['HSHD_NUM', 'LOYALTY_FLAG', 'AGE_RANGE', 'MARITAL_STATUS', 'INCOME_RANGE', 'HOMEOWNER_DESC', 'HSHD_COMPOSITION', 'HSHD_SIZE', 'CHILDREN'],
    'products': ['PRODUCT_NUM', 'DEPARTMENT', 'COMMODITY', 'BRAND_TYPE', 'NATURAL_ORGANIC_FLAG'],
    'transactions': ['BASKET_NUM', 'HSHD_NUM', 'PURCHASE_DATE', 'PRODUCT_NUM', 'SPEND', 'UNITS', 'STORE_REGION', 'WEEK_NUM', 'YEAR']
}
ALIASES = {
    'L': 'LOYALTY_FLAG', 'MARITAL': 'MARITAL_STATUS', 'HOMEOWNER': 'HOMEOWNER_DESC',
    'HH_SIZE': 'HSHD_SIZE', 'BRAND_TY': 'BRAND_TYPE', 'PURCHASE_': 'PURCHASE_DATE',
    'DATE': 'PURCHASE_DATE', 'STORE_R': 'STORE_REGION'
}
KEYS = {
    'households': ['HSHD_NUM'], 'products': ['PRODUCT_NUM'],
    'transactions': ['BASKET_NUM', 'PRODUCT_NUM']
}

def filterTransactions(df):
    dates = df['PURCHASE_DATE']
    return df[dates.dt.month.isin([8, 9, 10, 11, 12]) & (dates.dt.day > dates.dt.days_in_month - 7)]

def cleanData(df, table):
    df = df.copy()
    df.columns = df.columns.str.strip().str.upper()
    df = df.rename(columns=ALIASES)
    if sorted(df.columns) != sorted(COLUMNS[table]):
        raise ValueError(f'Invalid columns for {table}')

    df = df[COLUMNS[table]]
    for col in df.select_dtypes(include=['object', 'string']):
        df[col] = df[col].str.strip().replace(['null', 'NULL', ''], None)

    for col in ['HSHD_NUM', 'PRODUCT_NUM', 'BASKET_NUM', 'WEEK_NUM', 'YEAR', 'UNITS', 'SPEND']:
        if col in df:
            df[col] = pd.to_numeric(df[col])
            if col != 'SPEND':
                if df[col].isna().any() or not df[col].mod(1).eq(0).all() or not df[col].map(lambda n: -(2**63) <= int(n) < 2**63).all():
                    raise ValueError(f'Invalid integer in {col}')
                df[col] = df[col].astype('int64')

    if table == 'transactions':
        df['PURCHASE_DATE'] = pd.to_datetime(df['PURCHASE_DATE'], format='mixed')
        if df.isna().any().any() or not df['YEAR'].eq(df['PURCHASE_DATE'].dt.year).all():
            raise ValueError('Invalid transaction data')
        df = filterTransactions(df)

    if df[KEYS[table]].isna().any().any() or df.duplicated(KEYS[table]).any():
        raise ValueError(f'Missing or duplicate key in {table}')
    return df.reset_index(drop=True)

def readData(source, table):
    return cleanData(pd.read_csv(source, dtype=str), table)

def loadLocalTables(dataDir=DATA_DIR):
    return {table: readData(Path(dataDir) / f'400_{table}.csv', table) for table in COLUMNS}

def joinRetailData(tables):
    df = tables['transactions'].merge(tables['households'], on='HSHD_NUM')
    df = df.merge(tables['products'], on='PRODUCT_NUM')
    if len(df) != len(tables['transactions']):
        raise ValueError('Invalid household or product references')
    return df

def getLocalRetailData(dataDir=DATA_DIR):
    return joinRetailData(loadLocalTables(dataDir))

if __name__ == '__main__':
    print(getLocalRetailData().shape)