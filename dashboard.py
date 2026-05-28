import streamlit as st
import json
import os
import sqlite3
import pandas as pd
import time

SETTINGS_FILE = 'settings.json'
DB_FILE = 'trades.db'
KEYS_FILE = 'api_keys.json'
STATE_FILE = 'state.json' 

DEFAULT_SETTINGS = {
    "system": {"radar_enabled": True, "sniper_enabled": True, "max_open_trades": 2},
    "trading": {"position_size_usdt": 1000, "leverage": 20, "take_profit_pct": 1.0, "take_profit_type": "LIMIT"},
    "radar": {"drop_percent": 1.5, "drop_timeframe_sec": 60, "btc_dump_pct": 1.0, "heavy_coins": "BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT"},
    "sniper": {"stalking_timeout_sec": 180, "cancel_on_recovery_pct": 1.0},
    "entry_density": {"use_density": True, "use_spot_density": True, "density_multiplier": 5.0, "price_distance_pct": 0.5, "eat_threshold_pct": 0.90},
    "entry_tape": {"use_tape": True, "use_spot_tape": True, "tape_window_sec": 60, "tape_buy_multiplier": 4.0, "min_tape_volume_usdt": 50000.0, "stop_loss_behind_low_pct": 0.1}
}

st.set_page_config(page_title="Binance Sniper Bot", page_icon="🎯", layout="wide")

def load_json(filepath, default):
    if not os.path.exists(filepath): return default
    try:
        with open(filepath, 'r', encoding='utf-8') as f: 
            data = json.load(f)
            for k in default:
                if k not in data: data[k] = default[k]
            return data
    except Exception: return default

def save_json(filepath, data):
    with open(filepath, 'w', encoding='utf-8') as f: json.dump(data, f, indent=4)

settings = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
if not os.path.exists(SETTINGS_FILE): save_json(SETTINGS_FILE, settings)

st.sidebar.title("🛑 СТОП-КРАН")
settings["system"]["radar_enabled"] = st.sidebar.toggle("📡 РАДАР (Поиск)", value=settings["system"].get("radar_enabled", True))
settings["system"]["sniper_enabled"] = st.sidebar.toggle("🥷 СНАЙПЕР (Вход)", value=settings["system"].get("sniper_enabled", True))
st.sidebar.markdown("---")
if st.sidebar.button("💾 Применить рубильники", use_container_width=True):
    save_json(SETTINGS_FILE, settings)
    st.sidebar.success("Статус обновлен!")

st.title("⚙️ Панель управления ботом")

tab_monitor, tab_keys, tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "👁️ LIVE Мониторинг", "🔑 Ключи API", "💰 Торговля", "📡 Радар", "🎯 Снайпер", "🧱 Плотность", "📜 Лента", "📊 Статистика"
])

with tab_monitor:
    st.subheader("Мониторинг процессов в реальном времени")
    col_auto, _ = st.columns([1, 4])
    with col_auto: auto_refresh = st.toggle("🔄 Автообновление (2 сек)", value=True)
    
    st.markdown("### 🥷 Снайперы в засаде")
    bot_state = load_json(STATE_FILE, {})
    if bot_state:
        ambush_data = []
        for sym, data in bot_state.items():
            if isinstance(data, dict):
                time_in_ambush = int(time.time() - data.get("start_time", time.time()))
                ambush_data.append({"Пара": sym, "Статус": data.get("status", "В работе"), "Время в засаде": f"{time_in_ambush} сек"})
        if ambush_data: st.table(pd.DataFrame(ambush_data))
        else: st.info("Тишина. Снайперы ждут пролива.")
    else: st.info("Тишина. Снайперы ждут пролива.")

    st.markdown("---")
    st.markdown("### 🟢 Открытые позиции (В рынке)")
    if os.path.exists(DB_FILE):
        conn = sqlite3.connect(DB_FILE)
        try:
            df_open = pd.read_sql_query("SELECT symbol as 'Пара', side as 'Направление', entry_price as 'Цена входа', volume_usdt as 'Объем ($)', open_time as 'Время открытия' FROM trades WHERE status = 'OPEN'", conn)
            if not df_open.empty: st.dataframe(df_open, use_container_width=True, hide_index=True)
            else: st.write("Нет активных позиций.")
        except Exception: st.write("Нет активных позиций.")
        finally: conn.close()

with tab_keys:
    keys_data = load_json(KEYS_FILE, {})
    with st.expander("➕ Добавить аккаунт", expanded=not bool(keys_data)):
        c1, c2 = st.columns(2)
        with c1: new_acc, new_api = st.text_input("Название"), st.text_input("API Key")
        with c2: 
            new_secret = st.text_input("Secret Key", type="password")
            st.write("")
            if st.button("💾 Сохранить", use_container_width=True):
                if new_acc and new_api and new_secret:
                    keys_data[new_acc] = {"API_KEY": new_api.strip(), "SECRET_KEY": new_secret.strip()}
                    save_json(KEYS_FILE, keys_data); st.rerun()
    if keys_data:
        for acc in list(keys_data.keys()):
            c1, c2 = st.columns([5, 1])
            c1.info(f"👤 {acc} | Ключ: {keys_data[acc]['API_KEY'][:8]}...")
            if c2.button("🗑 Удалить", key=f"del_{acc}", use_container_width=True): del keys_data[acc]; save_json(KEYS_FILE, keys_data); st.rerun()

with tab1:
    settings["system"]["max_open_trades"] = st.number_input("Максимум одновременных сделок (шт)", value=int(settings["system"].get("max_open_trades", 2)), min_value=1, max_value=10)
    settings["trading"]["position_size_usdt"] = st.number_input("Объем (USDT)", value=float(settings["trading"]["position_size_usdt"]), step=50.0)
    settings["trading"]["leverage"] = st.number_input("Плечо", value=int(settings["trading"]["leverage"]), min_value=1, max_value=125)
    settings["trading"]["take_profit_pct"] = st.number_input("Take-Profit (%)", value=float(settings["trading"]["take_profit_pct"]), step=0.1)

with tab2:
    settings["radar"]["drop_percent"] = st.number_input("Триггер падения (%)", value=float(settings["radar"]["drop_percent"]), step=0.001, format="%.3f")
    settings["radar"]["drop_timeframe_sec"] = st.number_input("Время падения (сек)", value=int(settings["radar"]["drop_timeframe_sec"]), step=10)
    current_btc_drop = settings["radar"].get("btc_dump_pct", 1.0)
    current_heavy = settings["radar"].get("heavy_coins", "BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT")
    settings["radar"]["btc_dump_pct"] = st.number_input("Падение BTC для 'Паники' (%)", value=float(current_btc_drop), step=0.1)
    settings["radar"]["heavy_coins"] = st.text_input("Белый список 'Тяжелых монет' (через запятую)", value=current_heavy)

with tab3:
    settings["sniper"]["stalking_timeout_sec"] = st.number_input("Макс. время засады (сек)", value=int(settings["sniper"]["stalking_timeout_sec"]), step=10)

with tab4:
    settings["entry_density"]["use_density"] = st.toggle("Искать плотность на ФЬЮЧЕРСАХ", value=settings["entry_density"]["use_density"])
    settings["entry_density"]["use_spot_density"] = st.toggle("Искать плотность на СПОТЕ", value=settings["entry_density"].get("use_spot_density", True))
    settings["entry_density"]["density_multiplier"] = st.number_input("Множитель объема (Плотность)", value=float(settings["entry_density"]["density_multiplier"]), step=0.5)

with tab5:
    settings["entry_tape"]["use_tape"] = st.toggle("Анализ ленты на ФЬЮЧЕРСАХ", value=settings["entry_tape"].get("use_tape", True))
    settings["entry_tape"]["use_spot_tape"] = st.toggle("Анализ ленты на СПОТЕ", value=settings["entry_tape"].get("use_spot_tape", True))
    settings["entry_tape"]["tape_window_sec"] = st.number_input("Окно анализа ленты (сек)", value=int(settings["entry_tape"].get("tape_window_sec", 60)))
    settings["entry_tape"]["tape_buy_multiplier"] = st.number_input("Множитель покупок (x раз больше продаж)", value=float(settings["entry_tape"].get("tape_buy_multiplier", 4.0)), step=0.5)
    settings["entry_tape"]["min_tape_volume_usdt"] = st.number_input("Мин. объем покупок ($)", value=float(settings["entry_tape"].get("min_tape_volume_usdt", 50000.0)), step=5000.0)
    settings["entry_tape"]["stop_loss_behind_low_pct"] = st.number_input("Стоп за лой ленты (%)", value=float(settings["entry_tape"].get("stop_loss_behind_low_pct", 0.1)), step=0.05)

with tab6:
    st.subheader("📊 Аналитика и кривая доходности")
    period = st.selectbox("⏳ Выберите период:", ["Все время", "Сегодня", "Последние 7 дней", "Последние 30 дней"])
    
    if os.path.exists(DB_FILE):
        conn = sqlite3.connect(DB_FILE)
        try:
            df_closed = pd.read_sql_query("SELECT * FROM trades WHERE status = 'CLOSED'", conn)
        except Exception: df_closed = pd.DataFrame()
        finally: conn.close()
        
        if not df_closed.empty:
            df_closed['open_time'] = pd.to_datetime(df_closed['open_time'])
            now = pd.Timestamp.utcnow()
            
            if period == "Сегодня": df_filtered = df_closed[df_closed['open_time'].dt.date == now.date()]
            elif period == "Последние 7 дней": df_filtered = df_closed[df_closed['open_time'] >= (now - pd.Timedelta(days=7))]
            elif period == "Последние 30 дней": df_filtered = df_closed[df_closed['open_time'] >= (now - pd.Timedelta(days=30))]
            else: df_filtered = df_closed
                
            if not df_filtered.empty:
                df_filtered = df_filtered.sort_values(by='open_time')
                c1, c2, c3 = st.columns(3)
                total_pnl = df_filtered['pnl_usdt'].sum()
                c1.metric("PnL за период", f"{total_pnl:.2f} USDT")
                c2.metric("Количество сделок", len(df_filtered))
                winrate = (len(df_filtered[df_filtered['pnl_usdt'] > 0]) / len(df_filtered) * 100)
                c3.metric("Винрейт", f"{winrate:.1f} %")
                
                st.markdown("---")
                st.markdown("### 📈 Динамика PnL (Equity)")
                df_filtered['Динамика депозита'] = df_filtered['pnl_usdt'].cumsum()
                chart_data = df_filtered.set_index('open_time')[['Динамика депозита']]
                st.line_chart(chart_data)

                st.markdown("---")
                st.markdown("### 📜 История сделок")
                display_df = df_filtered.drop(columns=['Динамика депозита'])
                st.dataframe(
                    display_df.style.map(
                        lambda x: 'color: #00FF00' if isinstance(x, (int, float)) and x > 0 
                        else ('color: #FF0000' if isinstance(x, (int, float)) and x < 0 else ''), 
                        subset=['pnl_usdt']
                    ), 
                    hide_index=True, use_container_width=True
                )
            else: st.info(f"Нет закрытых сделок за выбранный период: {period}")
        else: st.info("Бот еще не закрыл ни одной сделки. База данных пуста.")
    else: st.error("Файл базы данных trades.db не найден.")

st.markdown("---")
if st.button("💾 Сохранить настройки", use_container_width=True): save_json(SETTINGS_FILE, settings); st.success("Сохранено!")
if auto_refresh: time.sleep(2); st.rerun()
