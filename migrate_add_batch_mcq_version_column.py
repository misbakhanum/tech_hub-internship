import sqlite3

def migrate_add_batch_mcq_version_column(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Add the batch_mcq_version column to the batch table
        cursor.execute("ALTER TABLE batch ADD COLUMN batch_mcq_version INTEGER DEFAULT 0;")
        conn.commit()
        print("Column 'batch_mcq_version' added successfully to batch table.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_add_batch_mcq_version_column(db_path)
