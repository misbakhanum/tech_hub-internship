import sqlite3

def add_marks_column(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        cursor.execute("ALTER TABLE mcq ADD COLUMN marks INTEGER NOT NULL DEFAULT 0;")
        conn.commit()
        print("Column 'marks' added successfully.")
    except sqlite3.OperationalError as e:
        print(f"Error: {e}")
    finally:
        conn.close()

def add_order_column_to_batch_mcq(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Check if 'order' column already exists
        cursor.execute("PRAGMA table_info(batch_mcq);")
        columns = [info[1] for info in cursor.fetchall()]
        if 'order' not in columns:
            cursor.execute("ALTER TABLE batch_mcq ADD COLUMN 'order' INTEGER NOT NULL DEFAULT 0;")
            conn.commit()
            print("Column 'order' added to batch_mcq successfully.")
        else:
            print("Column 'order' already exists in batch_mcq.")
    except sqlite3.OperationalError as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    add_marks_column(db_path)
    add_order_column_to_batch_mcq(db_path)
