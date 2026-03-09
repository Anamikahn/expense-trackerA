from flask import Flask, request, jsonify
from flask_cors import CORS
import mysql.connector
from datetime import datetime

app = Flask(__name__)
CORS(app)

# ---------------- DATABASE CONNECTION ----------------
# ---------------- DATABASE CONNECTION ----------------
import threading
from decimal import Decimal

_db_local = threading.local()

def get_db():
    if not hasattr(_db_local, "conn") or not _db_local.conn.is_connected():
        _db_local.conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="heeseung",
            database="mini_project_db"
        )
    return _db_local.conn

class _FakeGlobalConn:
    def commit(self):
        get_db().commit()
    def is_connected(self):
        return get_db().is_connected()

mysql_conn = _FakeGlobalConn()

def get_cursor(dictionary=False):
    conn = get_db()
    try:
        conn.ping(reconnect=True, attempts=3, delay=1)
    except Exception:
        _db_local.conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="heeseung",
            database="mini_project_db"
        )
        conn = _db_local.conn
    
    return conn.cursor(buffered=True, dictionary=dictionary)

# ---------------- MIGRATION ----------------
def run_migrations():
    print("Checking for database migrations...")
    cur = get_cursor()
    try:
        # Check if 'status' column exists in 'expenses'
        cur.execute("SHOW COLUMNS FROM expenses LIKE 'status'")
        result = cur.fetchone()
        if not result:
            print("Adding 'status' column to expenses table...")
            cur.execute("ALTER TABLE expenses ADD COLUMN status VARCHAR(20) DEFAULT 'confirmed'")
            mysql_conn.commit()
            print("Migration successful: 'status' column added.")
        else:
            print("Migration check: 'status' column already exists.")
            
        # Check if 'entry_method' column exists
        cur.execute("SHOW COLUMNS FROM expenses LIKE 'entry_method'")
        result = cur.fetchone()
        if not result:
            print("Adding 'entry_method' column to expenses table...")
            cur.execute("ALTER TABLE expenses ADD COLUMN entry_method VARCHAR(20) DEFAULT 'manual'")
            mysql_conn.commit()
            print("Migration successful: 'entry_method' column added.")
        
        # Check if 'merchant' column exists (from friend's schema) - REMOVE IF NOT NEEDED
        # cur.execute("SHOW COLUMNS FROM expenses LIKE 'merchant'")
        # result = cur.fetchone()
        # if not result:
        #     print("Adding 'merchant' column to expenses table...")
        #     cur.execute("ALTER TABLE expenses ADD COLUMN merchant VARCHAR(100) DEFAULT 'Unknown'")
        #     mysql_conn.commit()
        #     print("Migration successful: 'merchant' column added.")
        # else:
        #     print("Migration check: 'merchant' column already exists.")
        
        # Create budgets table if it doesn't exist (from friend's schema)
        cur.execute("SHOW TABLES LIKE 'budgets'")
        result = cur.fetchone()
        if not result:
            print("Creating 'budgets' table...")
            cur.execute("""
                CREATE TABLE budgets (
                    user_id INT,
                    monthly_limit DECIMAL(10,2) NOT NULL,
                    month INT,
                    year INT,
                    PRIMARY KEY (user_id, month, year),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    );
            """)
            mysql_conn.commit()
            print("Migration successful: 'budgets' table created.")
        else:
            print("Migration check: 'budgets' table already exists.")

        cur.execute("SHOW COLUMNS FROM wishlist LIKE 'previous_saved'")
        result = cur.fetchone()
        if not result:
            print("Adding 'previous_saved' column to wishlist table...")
            cur.execute("ALTER TABLE wishlist ADD COLUMN previous_saved DECIMAL(10,2) DEFAULT 0.00")
            mysql_conn.commit()
            print("Migration successful: 'previous_saved' column added.")

    except Exception as e:
        print(f"Migration error: {e}")
    finally:
        cur.close()

# Run migrations on startup
run_migrations()

# ---------------- GLOBAL LOGIN STATE ----------------
logged_in_user = {
    "id": None,
    "role": None
}

def is_empty(value):
    return value is None or str(value).strip() == ""

# ---------------- AUTH MODULE ----------------

@app.route('/signup', methods=['POST'])
def signup():
    data = request.json
    username, password, phone, balance = data.get('username'), data.get('password'), data.get('phone'), data.get('balance')
    if is_empty(username) or is_empty(password) or is_empty(phone) or balance is None:
        return jsonify({"success": False, "message": "All fields required"}), 400
    cur = get_cursor() 
    cur.execute("SELECT id FROM users WHERE username=%s", (username,))
    if cur.fetchone():
        cur.close()
        return jsonify({"success": False, "message": "Username exists"}), 409
    cur.execute("INSERT INTO users(username, password, phone, balance, role) VALUES (%s, %s, %s, %s, 'user')",
                (username, password, phone, balance))
    mysql_conn.commit()
    cur.close()
    return jsonify({"success": True}), 201

@app.route('/login', methods=['POST'])
def login():
    global logged_in_user
    data = request.json
    username, password = data.get('username'), data.get('password')
    cur = get_cursor() 
    cur.execute("SELECT id, balance, role, is_active FROM users WHERE username=%s AND password=%s", (username, password))
    user = cur.fetchone()
    cur.close()
    if not user:
        return jsonify({"success": False, "message": "Invalid credentials"}), 401
    if not user[3]:
        return jsonify({"success": False, "message": "Account deactivated"}), 403
    logged_in_user["id"], logged_in_user["role"] = user[0], user[2]
    return jsonify({"success": True, "id": user[0], "role": user[2], "balance": float(user[1]) if user[2] == 'user' else None})

@app.route('/logout', methods=['POST'])
def logout():
    logged_in_user["id"], logged_in_user["role"] = None, None
    return jsonify({"success": True})

@app.route('/balance', methods=['GET'])
def get_balance():
    if logged_in_user["id"] is None or logged_in_user["role"] != 'user':
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    cur = get_cursor() 
    cur.execute("SELECT balance FROM users WHERE id=%s", (logged_in_user["id"],))
    result = cur.fetchone()
    cur.close()
    if result:
        return jsonify({"balance": float(result[0])})
    return jsonify({"success": False, "message": "User not found"}), 404

# ================= USER MODULE (VIEW, ADD, EDIT, DELETE) =================

@app.route('/expenses', methods=['GET'])
def get_expenses():
    if logged_in_user["role"] != 'user': 
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    
    # Optional filtering by status
    status_filter = request.args.get('status') # 'pending' or 'confirmed'
    
    cur = get_cursor() 
    
    if status_filter:
        query = "SELECT id, amount, date, time, category, type, status, entry_method FROM expenses WHERE user_id=%s AND status=%s ORDER BY date DESC, time DESC"
        params = (logged_in_user["id"], status_filter)
    else:
        # Default behavior: Show all (or client can filter) - let's return all and let client decide, 
        # but traditionally 'status' might be useful context.
        query = "SELECT id, amount, date, time, category, type, status, entry_method FROM expenses WHERE user_id=%s ORDER BY date DESC, time DESC"
        params = (logged_in_user["id"],)
        
    cur.execute(query, params)
    rows = cur.fetchall()
    cur.close()
    return jsonify([{
        "id": r[0],
        "amount": float(r[1]),
        "date": str(r[2]),
        "time": str(r[3]),
        "category": r[4],
        "type": r[5],
        "status": r[6],
        "entry_method": r[7]
    } for r in rows])
    
@app.route('/expenses', methods=['POST'])
def add_expense():

    if logged_in_user["role"] != 'user':
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    data = request.json
    amount = data.get('amount')
    category = data.get('category')
    t_type = data.get('type', 'expense')
    status = data.get('status', 'confirmed')
    entry_method = data.get('entry_method', 'manual')

    date_val = data.get('date')
    time_val = data.get('time')

    if amount is None or amount <= 0:
        return jsonify({"success": False, "message": "Invalid amount"}), 400

    now = datetime.now()
    final_date = date_val if date_val else now.date()
    final_time = time_val if time_val else now.time()

    cur = get_cursor(dictionary=True)

    cur.execute(
        """INSERT INTO expenses(amount,date,time,category,user_id,type,status,entry_method)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (amount, final_date, final_time, category,
         logged_in_user["id"], t_type, status, entry_method)
    )

    # update balance
    if status == 'confirmed':
        adj = amount if t_type == 'income' else -amount
        cur.execute(
            "UPDATE users SET balance = balance + %s WHERE id=%s",
            (adj, logged_in_user["id"])
        )

    # --- WISHLIST SPENDABLE BALANCE CHECK ---

    if status == 'confirmed':
        # get actual balance
        cur.execute(
            "SELECT balance FROM users WHERE id=%s",
            (logged_in_user["id"],)
        )
        actual_balance = float(cur.fetchone()["balance"])

        cur.execute("""
            SELECT COALESCE(SUM(total_saved),0) AS saved
            FROM wishlist
            WHERE user_id=%s
        """, (logged_in_user["id"],))
        saved_amount = float(cur.fetchone()["saved"])

        if actual_balance < saved_amount:
            # Move total_saved to previous_saved for recovery, then zero out total_saved
            cur.execute("""
                UPDATE wishlist SET previous_saved = total_saved, total_saved = 0 WHERE user_id=%s AND total_saved > 0
            """, (logged_in_user["id"],))
            # No longer deleting from wishlist_savings to preserve transaction history

    alert = None

    if status == 'confirmed' and t_type == 'expense':

        # get budget
        cur.execute("""
        SELECT monthly_limit
        FROM budgets
        WHERE user_id=%s
        AND month=MONTH(CURDATE())
        AND year=YEAR(CURDATE())
        """,(logged_in_user["id"],))

        budget = cur.fetchone()

        if budget:

            limit = float(budget["monthly_limit"])

            cur.execute("""
            SELECT COALESCE(SUM(amount),0) AS total_spent
            FROM expenses
            WHERE user_id=%s
            AND type='expense'
            AND MONTH(date)=MONTH(CURDATE())
            AND YEAR(date)=YEAR(CURDATE())
            """,(logged_in_user["id"],))

            spent = float(cur.fetchone()["total_spent"])

            if limit > 0:

                percent = (spent/limit)*100
                alert = None   # 🔴 THIS LINE IS REQUIRED

                if percent >= 90:
                    alert = "🚨 Critical: 90% of your monthly budget used"
                elif percent >= 75:
                    alert = "⚠ Warning: 75% of your monthly budget used"
                elif percent >= 50:
                    alert = "ℹ Notice: 50% of your monthly budget used"

                if alert:

                    # prevent duplicate alerts
                    cur.execute("""
                    SELECT id FROM notifications
                    WHERE user_id=%s
                    AND message=%s
                    AND MONTH(created_at)=MONTH(CURDATE())
                    AND YEAR(created_at)=YEAR(CURDATE())
                    """,(logged_in_user["id"], alert))

                    existing = cur.fetchone()

                    if not existing:
                        cur.execute("""
                        INSERT INTO notifications (user_id,message)
                        VALUES (%s,%s)
                        """,(logged_in_user["id"], alert))

    mysql_conn.commit()
    cur.close()

    return jsonify({
        "success": True,
        "alert": alert
    }), 201



@app.route('/expenses/server_sync', methods=['POST'])
def sync_pending_expenses():
    """
    Endpoint to receive a batch of pending expenses from the client (e.g., from SMS Sync).
    Avoids duplicates based on amount, date, and time? Or just inserts them as pending.
    """
    if logged_in_user["role"] != 'user':
        return jsonify({"success": False, "message": "Unauthorized"}), 401
        
    data = request.json
    expenses_list = data.get('expenses', [])
    
    if not expenses_list:
        return jsonify({"success": True, "message": "No expenses to sync"}), 200
        
    cur = get_cursor() 
    count = 0
    
    for item in expenses_list:
        try:
            amount = item.get('amount')
            date_str = item.get('date')
            time_str = item.get('time', '00:00:00')
            category = item.get('category', 'Uncategorized') # Usually 'Uncategorized' for SMS
            t_type = item.get('type', 'expense')
            # merchant = item.get('merchant', 'Unknown')  # REMOVED
            
            # Simple duplicate check: if an identical pending expense exists for this user on this date/amount
            # This is heuristic, but prevents spamming refresh from adding duplicates
            cur.execute("""
                SELECT id FROM expenses 
                WHERE user_id=%s AND amount=%s AND date=%s AND type=%s AND status='pending'
            """, (logged_in_user["id"], amount, date_str, t_type))
            
            if cur.fetchone():
                print(f"Skipping duplicate pending expense: {amount} on {date_str}")
                continue

            cur.execute(
                "INSERT INTO expenses(amount, date, time, category, user_id, type, status, entry_method) VALUES (%s, %s, %s, %s, %s, %s, 'pending', 'sms')",
                (amount, date_str, time_str, category, logged_in_user["id"], t_type)
            )
            count += 1
        except Exception as e:
            print(f"Error syncing item {item}: {e}")
            
    mysql_conn.commit()
    cur.close()
    return jsonify({"success": True, "synced_count": count}), 201

@app.route('/expenses/confirm_sms', methods=['POST'])
def confirm_sms_expense():
    # ... Keeping for backward compatibility or direct calls if needed ...
    # But now using add_expense or sync_pending_expenses is preferred.
    # Let's redirect logic to add_expense for consistency if called directly.
    return add_expense()

@app.route('/expenses/<int:expense_id>', methods=['PUT'])
def edit_expense(expense_id):
    if logged_in_user["role"] != 'user': 
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    
    data = request.json
    cur = get_cursor() 
    
    cur.execute("SELECT amount, type, category, status FROM expenses WHERE id=%s AND user_id=%s", 
                (expense_id, logged_in_user["id"]))
    row = cur.fetchone()
    
    if not row: 
        cur.close()
        return jsonify({"success": False, "message": "Not found"}), 404
    
    old_amt, old_type, old_category, old_status = float(row[0]), row[1], row[2], row[3]
    new_amt = float(data.get('amount', old_amt))
    new_type = data.get('type', old_type)
    new_category = data.get('category', old_category)
    new_status = data.get('status', old_status)

    # Balance Adjustment Logic:
    # 1. If old was confirmed, reverting it:
    if old_status == 'confirmed':
        undo = -old_amt if old_type == 'income' else old_amt
        cur.execute("UPDATE users SET balance = balance + %s WHERE id=%s", (undo, logged_in_user["id"]))
        
    # 2. If new is confirmed, applying it:
    if new_status == 'confirmed':
        apply = new_amt if new_type == 'income' else -new_amt
        cur.execute("UPDATE users SET balance = balance + %s WHERE id=%s", (apply, logged_in_user["id"]))
    
    # Update the record
    cur.execute("UPDATE expenses SET amount=%s, category=%s, type=%s, status=%s WHERE id=%s", 
                (new_amt, new_category, new_type, new_status, expense_id))
    
    mysql_conn.commit()
    cur.close()
    return jsonify({"success": True})

@app.route('/expenses/<int:expense_id>', methods=['DELETE'])
def delete_expense(expense_id):
    if logged_in_user["role"] != 'user': 
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    
    cur = get_cursor() 
    cur.execute("SELECT amount, type, status FROM expenses WHERE id=%s AND user_id=%s", 
                (expense_id, logged_in_user["id"]))
    row = cur.fetchone()
    
    if not row: 
        cur.close()
        return jsonify({"success": False, "message": "Not found"}), 404
    
    amount, t_type, status = row[0], row[1], row[2]
    
    # Only reverse balance if it was confirmed
    if status == 'confirmed':
        reversal = -amount if t_type == 'income' else amount
        cur.execute("UPDATE users SET balance = balance + %s WHERE id=%s", 
                    (reversal, logged_in_user["id"]))
    
    cur.execute("DELETE FROM expenses WHERE id=%s", (expense_id,))
    
    mysql_conn.commit()
    cur.close()
    return jsonify({"success": True})

# ================= ADMIN MODULE (SEARCH, ANALYTICS, REMOVE) =================

@app.route('/admin/users', methods=['GET'])
def admin_users():
    if logged_in_user["role"] != 'admin': 
        return jsonify({"success": False, "message": "Admin only"}), 403
    
    # Get search query parameter
    q = request.args.get('q', '').strip()
    
    cur = get_cursor() 
    
    if q:
        # Search by username or phone
        cur.execute(
            "SELECT id, username, phone, balance, is_active FROM users WHERE role='user' AND (username LIKE %s OR phone LIKE %s)",
            (f"%{q}%", f"%{q}%")
        )
    else:
        # Get all users
        cur.execute("SELECT id, username, phone, balance, is_active FROM users WHERE role='user'")
    
    rows = cur.fetchall()
    cur.close()
    
    return jsonify([{
        "id": r[0],
        "username": r[1],
        "phone": r[2],
        "balance": float(r[3]),
        "active": bool(r[4])
    } for r in rows])

@app.route('/admin/users/<int:user_id>', methods=['DELETE'])
def admin_delete_user(user_id):
    if logged_in_user["role"] != 'admin': 
        return jsonify({"success": False, "message": "Admin only"}), 403
    
    cur = get_cursor() 
    
    # Check if user exists and is not an admin
    cur.execute("SELECT role FROM users WHERE id=%s", (user_id,))
    user = cur.fetchone()
    
    if not user:
        cur.close()
        return jsonify({"success": False, "message": "User not found"}), 404
    
    if user[0] == 'admin':
        cur.close()
        return jsonify({"success": False, "message": "Cannot delete admin"}), 403
    
    # Delete user (CASCADE will delete all expenses)
    cur.execute("DELETE FROM users WHERE id=%s", (user_id,))
    mysql_conn.commit()
    cur.close()
    
    return jsonify({"success": True, "message": "User removed successfully"})

@app.route('/admin/expenses', methods=['GET'])
def admin_expenses():
    if logged_in_user["role"] != 'admin': 
        return jsonify({"success": False, "message": "Admin only"}), 403
    
    cur = get_cursor() 
    cur.execute("""
        SELECT u.username, e.amount, e.category, e.date, e.type
        FROM expenses e
        JOIN users u ON e.user_id = u.id
        ORDER BY e.date DESC, e.time DESC
    """)
    rows = cur.fetchall()
    cur.close()
    
    return jsonify([{
        "username": r[0],
        "amount": float(r[1]),
        "category": r[2],
        "date": str(r[3]),
        "type": r[4]
    } for r in rows])

@app.route('/admin/analytics', methods=['GET'])
def admin_analytics():
    if logged_in_user["role"] != 'admin': 
        return jsonify({"success": False, "message": "Admin only"}), 403
    
    cur = get_cursor() 
    
    # Total users
    cur.execute("SELECT COUNT(*) FROM users WHERE role='user'")
    u_count = cur.fetchone()[0]
    
    # Total expenses (only expense type)
    cur.execute("SELECT IFNULL(SUM(amount), 0) FROM expenses WHERE type='expense'")
    e_sum = cur.fetchone()[0]
    
    cur.close()
    
    return jsonify({
        "total_users": u_count,
        "total_expenses": float(e_sum)
    })

#admin module end

#budget limit set stuff
@app.route('/budget/set', methods=['POST'])
def set_budget():
    data = request.json
    user_id = data['user_id']
    monthly_limit = data['monthly_limit']

    cursor = get_cursor() 

    cursor.execute("""
    INSERT INTO budgets (user_id, monthly_limit, month, year)
    VALUES (%s,%s,MONTH(CURDATE()),YEAR(CURDATE()))
    ON DUPLICATE KEY UPDATE monthly_limit = %s
    """,(user_id, monthly_limit, monthly_limit))

    mysql_conn.commit()
    cursor.close()

    return jsonify({"message":"Budget saved"})

#budget limit stuff still
@app.route('/budget/progress/<int:user_id>')
def budget_progress(user_id):

    cursor = get_cursor(dictionary=True)             

    cursor.execute("""
    SELECT monthly_limit
    FROM budgets
    WHERE user_id=%s
    AND month=MONTH(CURDATE())
    AND year=YEAR(CURDATE())
    """,(user_id,))

    budget = cursor.fetchone()

    if not budget:
        cursor.close()
        return jsonify({
            "monthly_limit":0,
            "total_expense":0,
            "progress":0
        })

    monthly_limit = float(budget['monthly_limit'])

    cursor.execute("""
    SELECT COALESCE(SUM(amount),0) as spent
    FROM expenses
    WHERE user_id=%s
    AND type='expense'
    AND MONTH(date)=MONTH(CURDATE())
    AND YEAR(date)=YEAR(CURDATE())
    """,(user_id,))

    row = cursor.fetchone()
    spent = float(row['spent']) if row and row['spent'] is not None else 0.0

    progress = min(spent / monthly_limit, 1) if monthly_limit > 0 else 0

    mysql_conn.commit()
    cursor.close()

    return jsonify({
        "monthly_limit": monthly_limit,
        "total_expense": spent,
        "progress": progress
    })

@app.route('/budget/check_alert/<int:user_id>')
def check_alert(user_id):

    cursor = get_cursor(dictionary=True)             

    cursor.execute("""
    SELECT monthly_limit
    FROM budgets
    WHERE user_id=%s
    AND month=MONTH(CURDATE())
    AND year=YEAR(CURDATE())
    """,(user_id,))

    budget = cursor.fetchone()

    if not budget:
        cursor.close()
        return jsonify({"alert":None})

    limit = float(budget['monthly_limit'])

    cursor.execute("""
    SELECT COALESCE(SUM(amount),0) as spent
    FROM expenses
    WHERE user_id=%s
    AND type='expense'
    AND MONTH(date)=MONTH(CURDATE())
    AND YEAR(date)=YEAR(CURDATE())
    """,(user_id,))

    spent = float(cursor.fetchone()['spent'])

    percent = (spent / limit) * 100 if limit > 0 else 0

    alert = None

    if percent >= 90:
        alert = "Critical: 90% of your budget used"
    elif percent >= 75:
        alert = "Warning: 75% of your budget used"
    elif percent >= 50:
        alert = "Notice: 50% of your budget used"

    mysql_conn.commit()
    cursor.close()

    return jsonify({
        "percent":percent,
        "alert":alert
    })

@app.route('/notifications/<int:user_id>')
def get_notifications(user_id):

    cursor = get_cursor(dictionary=True)             

    cursor.execute("""
    SELECT id, message, created_at
    FROM notifications
    WHERE user_id=%s
    ORDER BY created_at DESC
    """,(user_id,))

    notifications = cursor.fetchall()

    mysql_conn.commit()
    cursor.close()

    return jsonify(notifications)

#NEW ADDITIONS FOR WISHLIST MODULE STUFF

@app.route('/wishlist', methods=['POST'])
def add_wishlist_item():

    data = request.json
    user_id = data.get("user_id", logged_in_user["id"])

    item_name = data.get("item_name")
    target_amount = data.get("target_amount")

    if not item_name or not target_amount or not user_id:
        return jsonify({"success": False, "message": "Invalid data"}), 400

    cur = get_cursor()

    cur.execute("""
        INSERT INTO wishlist (user_id, item_name, target_amount, total_saved)
        VALUES (%s,%s,%s, 0.0)
    """,(user_id, item_name, target_amount))

    mysql_conn.commit()
    cur.close()

    return jsonify({"success": True}), 201

@app.route('/wishlist/<int:user_id>', methods=['GET'])
def get_wishlist(user_id):

    cur = get_cursor(dictionary=True)

    cur.execute("""
        SELECT id, item_name, target_amount, total_saved, previous_saved
        FROM wishlist
        WHERE user_id=%s
    """,(user_id,))

    items = cur.fetchall()
    
    for item in items:
        if isinstance(item.get('target_amount'), Decimal):
            item['target_amount'] = float(item['target_amount'])
        if isinstance(item.get('total_saved'), Decimal):
            item['total_saved'] = float(item['total_saved'])
        if isinstance(item.get('previous_saved'), Decimal):
            item['previous_saved'] = float(item['previous_saved'])
        elif item.get('previous_saved') is None:
            item['previous_saved'] = 0.0

    cur.close()

    return jsonify(items)

@app.route('/wishlist/save', methods=['POST'])
def save_to_wishlist():

    data = request.json
    user_id = data.get("user_id", logged_in_user["id"])
    wishlist_id = data.get("wishlist_id")
    amount = data.get("amount")

    if not wishlist_id or not amount or not user_id:
        return jsonify({"success": False, "message": "Invalid data"}), 400

    cur = get_cursor(dictionary=True)

    # record monthly contribution
    cur.execute("""
        INSERT INTO wishlist_savings
        (wishlist_id, user_id, amount, month, year)
        VALUES (%s,%s,%s,MONTH(CURDATE()),YEAR(CURDATE()))
    """,(wishlist_id, user_id, amount))

    # 2. update total_saved on wishlist item, and clear previous_saved because they are restoring it
    cur.execute("""
        UPDATE wishlist SET total_saved = total_saved + %s, previous_saved = 0.0
        WHERE id = %s AND user_id = %s
    """, (amount, wishlist_id, user_id))

    # 3. check reset rule:
    #    if actual_balance < total saved allocated → user can't cover it → reset
    cur.execute("SELECT balance FROM users WHERE id = %s", (user_id,))
    actual_balance = float(cur.fetchone()["balance"])

    cur.execute("""
        SELECT COALESCE(SUM(total_saved), 0) AS total_saved_sum
        FROM wishlist WHERE user_id = %s
    """, (user_id,))
    total_saved_sum = float(cur.fetchone()["total_saved_sum"])

    reset_triggered = False

    if actual_balance < total_saved_sum:
        # Move total_saved to previous_saved for recovery, then zero out total_saved
        cur.execute("""
            UPDATE wishlist SET previous_saved = total_saved, total_saved = 0 WHERE user_id=%s AND total_saved > 0
        """, (user_id,))
        reset_triggered = True

    mysql_conn.commit()
    cur.close()

    return jsonify({"success": True, "reset_triggered": reset_triggered})

@app.route('/wishlist/dismiss_recovery', methods=['POST'])
def dismiss_recovery():
    data = request.json
    user_id = data.get("user_id", logged_in_user["id"])
    wishlist_id = data.get("wishlist_id")

    if not wishlist_id or not user_id:
        return jsonify({"success": False, "message": "Invalid data"}), 400
        
    cur = get_cursor()
    cur.execute("""
        UPDATE wishlist SET previous_saved = 0.0 WHERE id=%s AND user_id=%s
    """, (wishlist_id, user_id))
    mysql_conn.commit()
    cur.close()
    
    return jsonify({"success": True})

@app.route('/wishlist/<int:wishlist_id>', methods=['DELETE'])
def delete_wishlist_item(wishlist_id):
    data = request.json or {}
    user_id = data.get("user_id", logged_in_user.get("id"))
    
    if not user_id:
        return jsonify({"success": False, "message": "Unauthorized or missing user_id"}), 401
        
    cur = get_cursor()
    cur.execute("""
        DELETE FROM wishlist WHERE id=%s AND user_id=%s
    """, (wishlist_id, user_id))
    
    # Check if a row was actually deleted (to prevent 200 on non-existent items)
    if cur.rowcount == 0:
        cur.close()
        return jsonify({"success": False, "message": "Item not found or unauthorized"}), 404
        
    mysql_conn.commit()
    cur.close()
    
    return jsonify({"success": True, "message": "Wishlist item deleted successfully"})

@app.route('/balances/<int:user_id>')
def get_balances(user_id):

    cur = get_cursor(dictionary=True)

    # actual balance
    cur.execute(
        "SELECT balance FROM users WHERE id=%s",
        (user_id,)
    )
    balance = float(cur.fetchone()["balance"])

    # saved amount
    cur.execute("""
        SELECT COALESCE(SUM(total_saved),0) AS saved
        FROM wishlist
        WHERE user_id=%s
    """,(user_id,))

    saved = float(cur.fetchone()["saved"])

    spendable = balance - saved

    cur.close()

    return jsonify({
        "actual_balance": balance,
        "saved_amount": saved,
        "spendable_balance": spendable
    })


# ---------------- RUN SERVER ----------------
if __name__ == '__main__':
    app.run(host="0.0.0.0",port=5000,debug=True)
