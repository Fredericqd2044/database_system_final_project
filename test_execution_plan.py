from database import engine
import xml.etree.ElementTree as ET

# Reuse the exact query from the performance test
with open("test_query_performance.py") as f:
    source = f.read()

query = source.split('query = """', 1)[1].split('"""', 1)[0]
query = query.replace("CustomerID = ?", "CustomerID = 1")

connection = engine.raw_connection()
cursor = connection.cursor()

try:
    cursor.execute("SET SHOWPLAN_XML ON;")
    cursor.execute(query)
    plan_xml = cursor.fetchone()[0]

    with open("risk_query_execution_plan.xml", "w") as f:
        f.write(plan_xml)

    root = ET.fromstring(plan_xml)
    ns = {
        "p": "http://schemas.microsoft.com/sqlserver/2004/07/showplan"
    }

    print("=" * 60)
    print("ML RISK QUERY - ESTIMATED EXECUTION PLAN")
    print("=" * 60)

    for op in root.findall(".//p:RelOp", ns):
        print(
            f"Physical operation: {op.get('PhysicalOp')} | "
            f"Logical operation: {op.get('LogicalOp')}"
        )

        for obj in op.findall("./*/p:Object", ns):
            print(f"  Table: {obj.get('Table')}")
            print(f"  Index: {obj.get('Index')}")

    print("\nExecution plan saved to risk_query_execution_plan.xml")

finally:
    try:
        cursor.execute("SET SHOWPLAN_XML OFF;")
    finally:
        cursor.close()
        connection.close()
