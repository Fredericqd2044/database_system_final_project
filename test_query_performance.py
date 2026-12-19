from database import engine
from time import perf_counter

query = """
WITH LatestScores AS (
    SELECT *,
        ROW_NUMBER() OVER (
            PARTITION BY ChronicCategory
            ORDER BY ScoreDate DESC, ScoreID DESC
        ) AS rn
    FROM dbo.CUSTOMER_RISK_SCORE
    WHERE CustomerID = ?
)
SELECT TOP 1
    RiskScore,
    RiskBand,
    ModelName,
    ModelVersion,
    ChronicCategory,
    ScoreDate
FROM LatestScores
WHERE rn = 1
ORDER BY
    CASE RiskBand
        WHEN 'High' THEN 3
        WHEN 'Medium' THEN 2
        WHEN 'Low' THEN 1
        ELSE 0
    END DESC,
    RiskScore DESC,
    ScoreID DESC;
"""

connection = engine.raw_connection()
cursor = connection.cursor()

try:
    cursor.execute("SET STATISTICS IO ON;")
    cursor.execute("SET STATISTICS TIME ON;")

    print("=" * 60)
    print("ML RISK RETRIEVAL PERFORMANCE TEST")
    print("=" * 60)

    start = perf_counter()
    cursor.execute(query, 1)

    while True:
        if cursor.description:
            for row in cursor.fetchall():
                print("\nQUERY RESULT:")
                print(row)

        for message in cursor.messages or []:
            print(message[1])

        if not cursor.nextset():
            break

    elapsed = (perf_counter() - start) * 1000

    print(f"\nClient elapsed time: {elapsed:.2f} ms")
    print("=" * 60)

finally:
    cursor.execute("SET STATISTICS IO OFF;")
    cursor.execute("SET STATISTICS TIME OFF;")
    cursor.close()
    connection.close()
