import argparse
from math import isfinite
from pathlib import Path

from data_utils import DATA_DIR, loadLocalTables
from database import azureConfigured, getAzureEngine, loadSettings

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=DATA_DIR)
    parser.add_argument('--schema-only', action='store_true', help='Update the Azure SQL schema without importing CSVs.')
    args = parser.parse_args()
    loadSettings()
    if not azureConfigured():
        parser.exit(1, 'Azure SQL configuration is missing. See .env.example.\n')

    if not args.schema_only:
        try:
            tables = loadLocalTables(args.data_dir)
            if any(data.empty for data in tables.values()) or not tables['transactions']['SPEND'].map(isfinite).all():
                raise ValueError('Each input table must contain data, and spending values must be finite.')
        except FileNotFoundError as error:
            parser.exit(1, f'Missing input file: {Path(error.filename).name}\n')
        except (ValueError, TypeError, OverflowError):
            parser.exit(1, 'The retail CSVs contain invalid data or no eligible transactions.\n')

    try:
        from azure_database import initializeDatabase, updateSchema
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError:
        parser.exit(1, 'Install the Python packages in requirements.txt first.\n')

    try:
        engine = getAzureEngine()
        if args.schema_only:
            updateSchema(engine)
            print('Azure SQL schema is up to date.')
            return
        initializeDatabase(engine, tables)
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    except (SQLAlchemyError, ImportError, TypeError) as error:
        parser.exit(1, f'Azure SQL initialization failed ({type(error).__name__}). Check the driver, connection settings, and database permissions.\n')

    for table, data in tables.items():
        print(f'{table}: {len(data):,} rows imported')

if __name__ == '__main__':
    main()