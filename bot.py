import asyncio
import json
import os
import time
import requests
import websockets
import random
from collections import deque
import database

SETTINGS_FILE = 'settings.json'
KEYS_FILE = 'api_keys.json'
STATE_FILE = 'state.json' 

# ОБНОВЛЕНИЕ ОТ 23.04.2026: Пути /market/...
WS_FUTURES_MULTIPLEX = "wss://fstream.binance.com/market/stream?streams="
WS_SPOT_MULTIPLEX = "wss://stream.binance.com:9443/stream?streams="

def load_settings():
    with open(SETTINGS_FILE, 'r', encoding='utf-8') as f: return json.load(f)

def load_keys():
    if not os.path.exists(KEYS_FILE): return {}
    with open(KEYS_FILE, 'r', encoding='utf-8') as f: return json.load(f)

async def save_state_loop(shared_state):
    while True:
        try:
            with open(STATE_FILE, 'w', encoding='utf-8') as f:
                json.dump(shared_state, f, ensure_ascii=False, indent=4)
        except Exception: pass
        await asyncio.sleep(1)

trade_lock = asyncio.Lock()

class Sniper:
    def __init__(self, symbol, settings, keys, shared_state):
        self.symbol = symbol
        self.spot_symbol = symbol.replace("1000", "").lower()
        self.futures_symbol = symbol.lower()
        self.settings = settings
        self.keys = keys
        self.shared_state = shared_state 
        self.is_active = True
        self.start_time = time.time()
        self.recent_trades = {"SPOT": deque(), "FUTURES": deque()}
        self.lowest_price = float('inf')
        
    def update_state(self, status):
        self.shared_state[self.symbol] = {"status": status, "start_time": self.start_time, "current_time": time.time()}

    async def run(self):
        if not self.settings.get("system", {}).get("sniper_enabled", True):
            print(f"🚫 [{self.symbol}] Снайпер отключен рубильником.")
            if self.symbol in self.shared_state: del self.shared_state[self.symbol]
            return

        print(f"🎯 [{self.symbol}] Снайпер в засаде! (Спот + Фьючи)")
        self.update_state("Слушаю Спот и Фьючерсы...")
        
        task_futures = asyncio.create_task(self.listen_futures())
        task_spot = asyncio.create_task(self.listen_spot())
        
        while self.is_active:
            if time.time() - self.start_time > self.settings["sniper"]["stalking_timeout_sec"]:
                print(f"⏰ [{self.symbol}] Время вышло. Тишина. Снайпер ушел.")
                self.is_active = False
                break
            
            if not load_settings().get("system", {}).get("sniper_enabled", True):
                print(f"🛑 [{self.symbol}] Снайпер принудительно отключен рубильником!")
                self.is_active = False
                break
                
            await asyncio.sleep(0.5)

        task_futures.cancel()
        task_spot.cancel()
        await asyncio.sleep(0.5)
        if self.symbol in self.shared_state: del self.shared_state[self.symbol]

    async def listen_futures(self):
        streams = []
        if self.settings["entry_density"].get("use_density", True): streams.append(f"{self.futures_symbol}@depth20@100ms")
        if self.settings["entry_tape"].get("use_tape", True): streams.append(f"{self.futures_symbol}@aggTrade")
        if not streams: return
        
        try:
            async with websockets.connect(WS_FUTURES_MULTIPLEX + '/'.join(streams)) as ws:
                while self.is_active:
                    msg = await ws.recv()
                    data = json.loads(msg)
                    if 'stream' not in data: continue
                    if "depth" in data['stream']: await self.process_depth(data['data'], "FUTURES")
                    elif "aggTrade" in data['stream']: await self.process_tape(data['data'], "FUTURES")
        except asyncio.CancelledError: pass
        except Exception as e: print(f"❌ Ошибка Фьючерсов {self.symbol}: {e}")

    async def listen_spot(self):
        streams = []
        if self.settings["entry_density"].get("use_spot_density", True): streams.append(f"{self.spot_symbol}@depth20@100ms")
        if self.settings["entry_tape"].get("use_spot_tape", True): streams.append(f"{self.spot_symbol}@aggTrade")
        if not streams: return
            
        try:
            async with websockets.connect(WS_SPOT_MULTIPLEX + '/'.join(streams)) as ws:
                while self.is_active:
                    msg = await ws.recv()
                    data = json.loads(msg)
                    if 'stream' not in data: continue
                    if "depth" in data['stream']: await self.process_depth(data['data'], "SPOT")
                    elif "aggTrade" in data['stream']: await self.process_tape(data['data'], "SPOT")
        except asyncio.CancelledError: pass
        except Exception as e: print(f"❌ Ошибка Спота {self.spot_symbol}: {e}")

    async def process_depth(self, event, market):
        bids = event.get('bids', event.get('b', []))
        if not bids: return
        
        total_vol = max_vol = best_bid_price = 0
        for price_str, qty_str in bids:
            usdt_vol = float(price_str) * float(qty_str)
            total_vol += usdt_vol
            if usdt_vol > max_vol:
                max_vol = usdt_vol
                best_bid_price = float(price_str)
                
        avg_vol = (total_vol - max_vol) / 19 if total_vol > max_vol else 1
        if max_vol > (avg_vol * self.settings["entry_density"]["density_multiplier"]) and max_vol > 0:
            if self.is_active: 
                self.is_active = False 
                self.update_state(f"ПЛИТА НА {market}! ВХОД...")
                print(f"🧱 [{self.symbol}] НАЙДЕНА ПЛИТА ({market})! Объем: {max_vol:.0f} USDT")
                await asyncio.shield(self.execute_trade(best_bid_price, f"DENSITY_{market}"))

    async def process_tape(self, event, market):
        price, qty = float(event['p']), float(event['q'])
        if price < self.lowest_price: self.lowest_price = price
            
        self.recent_trades[market].append((event['T'] / 1000.0, price * qty, not event['m']))
        window = self.settings["entry_tape"]["tape_window_sec"]
        
        while self.recent_trades[market] and (time.time() - self.recent_trades[market][0][0]) > window:
            self.recent_trades[market].popleft()
            
        buy_vol = sum(t[1] for t in self.recent_trades[market] if t[2])
        sell_vol = sum(t[1] for t in self.recent_trades[market] if not t[2])
        
        if buy_vol > self.settings["entry_tape"]["min_tape_volume_usdt"] and buy_vol > (sell_vol * self.settings["entry_tape"]["tape_buy_multiplier"]):
            if self.is_active:
                self.is_active = False
                self.update_state(f"ВЫКУП НА {market}! ВХОЖУ...")
                print(f"📈 [{self.symbol}] АГРЕССИВНЫЙ ВЫКУП ({market})! Покупки: {buy_vol:.0f}$")
                await asyncio.shield(self.execute_trade(price, f"TAPE_{market}"))

    async def execute_trade(self, entry_price, reason):
        async with trade_lock:
            open_trades_count = database.get_open_trades_count()
            max_trades = self.settings.get("system", {}).get("max_open_trades", 2)
            
            if open_trades_count >= max_trades:
                print(f"🛑 [{self.symbol}] БЛОКИРОВКА! Лимит сделок ({open_trades_count}/{max_trades}).")
                self.update_state("Отмена: Лимит сделок")
                return

            pos_size = self.settings["trading"]["position_size_usdt"]
            print(f"\n🚀 ОТПРАВЛЯЮ ОРДЕР В LONG ПО {self.symbol}! Цена: {entry_price} (Сигнал: {reason})")

            await asyncio.sleep(1) 
            if random.random() < 0.1:
                print(f"⚠️ [{self.symbol}] ПРОСКАЛЬЗЫВАНИЕ! Ордер не заполнен.")
                self.update_state("Отмена: Проскальзывание")
                return

            trade_id = database.log_open_trade(self.symbol, "LONG", entry_price, pos_size)
        self.update_state("В рынке: Жду Тейк или Стоп")
        
        tp_pct = self.settings["trading"]["take_profit_pct"] / 100
        sl_pct = 0.01 if "DENSITY" in reason else self.settings["entry_tape"]["stop_loss_behind_low_pct"] / 100
        
        take_profit_price = entry_price * (1 + tp_pct)
        stop_loss_price = entry_price * (1 - sl_pct)
        emergency_stop_price = entry_price * (1 - (sl_pct * 1.5)) 

        print(f"👀 Watchdog: Вход {entry_price:.4f} | TP {take_profit_price:.4f} | SL {stop_loss_price:.4f}")

        try:
            async with websockets.connect(f"wss://fstream.binance.com/market/ws/{self.futures_symbol}@miniTicker") as ws:
                while True:
                    msg = await ws.recv()
                    current_price = float(json.loads(msg)['c'])
                    
                    if current_price >= take_profit_price:
                        pnl = pos_size * tp_pct
                        print(f"✅ [{self.symbol}] СДЕЛКА ЗАКРЫТА! Профит: +{pnl:.2f} USDT\n")
                        database.log_close_trade(trade_id, current_price, pnl, "TAKE_PROFIT")
                        break
                    elif current_price <= stop_loss_price and current_price > emergency_stop_price:
                        pnl = - (pos_size * sl_pct)
                        print(f"❌ [{self.symbol}] СДЕЛКА ЗАКРЫТА ПО СТОПУ! Убыток: {pnl:.2f} USDT\n")
                        database.log_close_trade(trade_id, current_price, pnl, "STOP_LOSS")
                        break
                    elif current_price <= emergency_stop_price:
                        pnl = - (pos_size * ((entry_price - current_price) / entry_price))
                        print(f"🆘 [{self.symbol}] ЭКСТРЕННЫЙ СТОП! Убыток: {pnl:.2f} USDT\n")
                        database.log_close_trade(trade_id, current_price, pnl, "EMERGENCY_STOP")
                        break
        except asyncio.CancelledError:
            database.log_close_trade(trade_id, entry_price, 0, "SHUTDOWN")
            print(f"🛑 [{self.symbol}] Сделка закрыта при остановке бота.")
            raise
        except Exception as e:
            database.log_close_trade(trade_id, entry_price, 0, "SYSTEM_ERROR")

async def global_radar():
    settings = load_settings()
    keys = load_keys()
    shared_state = {} 
    asyncio.create_task(save_state_loop(shared_state))
    
    print("\n" + "="*50 + "\n🤖 БОТ ЦЕРБЕР ЗАПУЩЕН\n" + "="*50)
    print("⏳ Подключаюсь к Binance Futures...")
    
    price_history = {}
    
    async with websockets.connect("wss://fstream.binance.com/market/ws/!ticker@arr") as ws:
        print("🔓 Соединение установлено! Радар сканирует рынок...")
        while True:
            if int(time.time()) % 5 == 0: 
                settings = load_settings()
                keys = load_keys()
            
            message = await ws.recv()
            
            if not settings.get("system", {}).get("radar_enabled", True):
                price_history.clear() 
                continue
                
            tickers = json.loads(message)
            current_time = time.time()
            
            drop_pct = settings["radar"]["drop_percent"]
            timeframe = settings["radar"]["drop_timeframe_sec"]
            btc_dump_pct = settings["radar"].get("btc_dump_pct", 1.0)
            heavy_coins = [c.strip().upper() for c in settings["radar"].get("heavy_coins", "BTCUSDT, ETHUSDT").split(',')]
            
            for ticker in tickers:
                symbol = ticker['s']
                current_price = float(ticker['c'])
                
                if symbol not in price_history: price_history[symbol] = deque()
                price_history[symbol].append((current_time, current_price))
                
                while price_history[symbol] and (current_time - price_history[symbol][0][0]) > timeframe:
                    price_history[symbol].popleft()
            
            is_market_panic = False
            if "BTCUSDT" in price_history and len(price_history["BTCUSDT"]) > 1:
                btc_change = ((price_history["BTCUSDT"][-1][1] - price_history["BTCUSDT"][0][1]) / price_history["BTCUSDT"][0][1]) * 100
                if btc_change <= -btc_dump_pct: is_market_panic = True
            
            for symbol in list(price_history.keys()):
                if len(price_history[symbol]) > 1:
                    price_change = ((price_history[symbol][-1][1] - price_history[symbol][0][1]) / price_history[symbol][0][1]) * 100
                    
                    if price_change <= -drop_pct and symbol not in shared_state:
                        if is_market_panic and symbol not in heavy_coins: continue
                            
                        prefix = "🚨 КРАСНАЯ ТРЕВОГА (ТЯЖЕЛОВЕС):" if is_market_panic else "🚨 ПРОЛИВ:"
                        print(f"{prefix} {symbol} упал на {price_change:.3f}%!")
                        
                        shared_state[symbol] = {"status": "Запуск...", "start_time": time.time(), "current_time": time.time()}
                        sniper = Sniper(symbol, settings, keys, shared_state)
                        asyncio.create_task(sniper.run())
                        price_history[symbol].clear()

if __name__ == "__main__":
    database.init_db()
    try: asyncio.run(global_radar())
    except KeyboardInterrupt: print("\n🛑 Бот остановлен.")
