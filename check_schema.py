import sqlite3

def print_mcq_table_info(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(mcq);")
    columns = cursor.fetchall()
    print("Columns in mcq table:")
    for col in columns:
        print(col)
    conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    print_mcq_table_info(db_path)
