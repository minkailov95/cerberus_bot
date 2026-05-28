import sqlite3
import os

DB_FILE = 'trades.db'

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT,
            side TEXT,
            entry_price REAL,
            volume_usdt REAL,
            open_time DATETIME DEFAULT CURRENT_TIMESTAMP,
            close_price REAL,
            pnl_usdt REAL,
            close_reason TEXT,
            status TEXT
        )
    ''')
    cursor.execute("UPDATE trades SET status='CLOSED', close_reason='RESTART', close_price=entry_price, pnl_usdt=0 WHERE status='OPEN'")
    conn.commit()
    conn.close()

def log_open_trade(symbol, side, entry_price, volume_usdt):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO trades (symbol, side, entry_price, volume_usdt, status)
        VALUES (?, ?, ?, ?, 'OPEN')
    ''', (symbol, side, entry_price, volume_usdt))
    trade_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return trade_id

def log_close_trade(trade_id, close_price, pnl_usdt, close_reason):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE trades
        SET close_price = ?, pnl_usdt = ?, close_reason = ?, status = 'CLOSED'
        WHERE id = ?
    ''', (close_price, pnl_usdt, close_reason, trade_id))
    conn.commit()
    conn.close()

def get_open_trades_count():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM trades WHERE status = 'OPEN'")
    count = cursor.fetchone()[0]
    conn.close()
    return count
