import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

load_dotenv()

connection_url = URL.create(
    "mssql+pyodbc",
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.environ["DB_SERVER"],
    port=1433,
    database=os.environ["DB_NAME"],
    query={
        "driver": os.environ["DB_DRIVER"],
        "Encrypt": "yes",
        "TrustServerCertificate": "no",
        "Connection Timeout": "30",
    },
)

engine = create_engine(
    connection_url,
    pool_pre_ping=True,
    echo=False,
)


def test_connection():
    with engine.connect() as connection:
        database = connection.execute(
            text("SELECT DB_NAME()")
        ).scalar_one()

        customers = connection.execute(
            text("SELECT COUNT(*) FROM dbo.CUSTOMER")
        ).scalar_one()

        print("Connection successful!")
        print(f"Database: {database}")
        print(f"Total customers: {customers}")


if __name__ == "__main__":
    test_connection()
