//+------------------------------------------------------------------+
//|  BTCUSD_A12.mq5  ** BETA - NOT TESTED LIVE **                    |
//|  SP2L + S/R, BTCUSD M5, arm "A12 Mon-Fri only"                   |
//|  Winning config of the weekly refit (config 110, week 2026-01-05)|
//|  (config file: BTCUSD_A12_config.txt, weekly schedule: see below)|
//|  BETA: compile and test on a DEMO account first. SGB does not     |
//|  allow autonomous entry experts; use only for testing/backtest or |
//|  after written approval from the prop firm.                       |
//+------------------------------------------------------------------+
#property copyright "SP2L + S/R research, stage v2"
#property version   "2.00 BETA"
#property description "BETA / NOT TESTED LIVE: SP2L + S/R BTCUSD M5, Mon-Fri filter, 0.5% risk, 4% daily stop, 1:10 margin check"

#include <Trade\Trade.mqh>

// ---------------------------------------------------------------- inputs
input group "Config files (MQL5/Files)"
input string InpConfigFile    = "BTCUSD_A12_config.txt";   // base preset (key=value)
input string InpWeeklyFile    = "BTCUSD_A12_weekly.csv";   // week_start,config_file (optional)
input bool   InpUseWeeklyFile = true;                      // reload the config at each new UTC week

input group "Account"
input long   InpMagic         = 20260105;
input double InpStartBalance  = 1000.0;                    // prop account start balance (USD)
input int    InpServerToUtc   = 0;                         // broker server time minus UTC, in hours
input double InpLeverage      = 10.0;                      // 1:10 crypto leverage
input double InpMaxSpreadUsd  = 5.0;                       // skip entries when spread is wider (USD)
input int    InpSlippagePts   = 20;                        // deviation in points
input string InpComment       = "SP2L_A12";

// ---------------------------------------------------------------- strategy parameters
struct SParams
  {
   double pgap_atr;
   double spike_mult;
   string sl_mode;
   int    use_lowerlow_sl;
   int    swing_depth;
   int    atr_period;
   double atr_mult;
   double max_sl_atr;
   double tp_r;
   int    partial_1r;
   int    be_1r;
   int    entry_immediately;
   int    pending_bars;
   double limit_offset_atr;
   int    use_second_entry;
   double second_frac;
   double second_mult;
   int    second_confirm;
   int    use_candle_color;
   int    use_trend;
   int    max_opposite;
   int    use_ema;
   int    ema_len;
   int    use_adx;
   int    adx_len;
   double min_adx;
   int    use_adx_rising;
   int    sr_on;
   string sr_mode;
   string sr_tf;
   int    sr_before;
   int    sr_after;
   double sr_min_strength;
   double sr_buffer_atr;
   double sr_cluster;
   int    sess_start;
   int    sess_end;
   string weekday_filter;
   double risk_pct;
   double daily_stop_pct;
   double total_loss_pct;
  };
SParams P;

// ---------------------------------------------------------------- globals
CTrade   trade;
int      hATR = INVALID_HANDLE;
int      hEMA = INVALID_HANDLE;
int      hADX = INVALID_HANDLE;
double   g_atr_sig = 0.0;          // ATR at the signal bar (bar i)
double   g_atr_prev = 0.0;         // ATR at the bar before the signal (bar i-1)

datetime g_lastBarTime = 0;        // open time of the last M5 bar we processed
datetime g_lastWeek = 0;           // Monday 00:00 UTC of the loaded weekly config
datetime g_lastMonth = 0;
datetime g_dayKey = 0;
double   g_dayStartEquity = 0.0;
double   g_dayStartBalance = 0.0;
bool     g_dayHalted = false;

ulong    g_pendingTicket = 0;
ulong    g_posTicket = 0;
datetime g_sigTime = 0;
double   g_pendEntry = 0.0;
double   g_pendSL = 0.0;
double   g_pendTP = 0.0;
double   g_pendRisk = 0.0;
double   g_pendLots = 0.0;
int      g_pendDir = 0;
int      g_pendBars = 0;
bool     g_partialDone = false;
bool     g_beDone = false;
bool     g_secondDone = false;

// S/R book
#define SR_MAX 256
double   g_srP[SR_MAX];
int      g_srK[SR_MAX];
int      g_srTouch[SR_MAX];
double   g_srTol[SR_MAX];
datetime g_srBorn[SR_MAX];
bool     g_srOut[SR_MAX];
int      g_srN = 0;

//+------------------------------------------------------------------+
//| small helpers                                                     |
//+------------------------------------------------------------------+
double StrToD(const string s) { return StringToDouble(s); }
int    StrToI(const string s) { return (int)StringToInteger(s); }

void Defaults()
  {
   P.pgap_atr = 0.35;      P.spike_mult = 1.0;    P.sl_mode = "atr";
   P.use_lowerlow_sl = 1;  P.swing_depth = 5;     P.atr_period = 14;
   P.atr_mult = 1.0;       P.max_sl_atr = 2.0;    P.tp_r = 1.2;
   P.partial_1r = 1;       P.be_1r = 0;           P.entry_immediately = 0;
   P.pending_bars = 24;    P.limit_offset_atr = 0.02;
   P.use_second_entry = 0; P.second_frac = 0.66;  P.second_mult = 2.0;
   P.second_confirm = 1;   P.use_candle_color = 1; P.use_trend = 1;
   P.max_opposite = 0;     P.use_ema = 0;         P.ema_len = 20;
   P.use_adx = 0;          P.adx_len = 14;        P.min_adx = 30.0;
   P.use_adx_rising = 0;   P.sr_on = 1;           P.sr_mode = "block";
   P.sr_tf = "M5";         P.sr_before = 5;       P.sr_after = 3;
   P.sr_min_strength = 50.0; P.sr_buffer_atr = 0.25; P.sr_cluster = 0.5;
   P.sess_start = 7;       P.sess_end = 21;       P.weekday_filter = "mon_fri";
   P.risk_pct = 0.5;       P.daily_stop_pct = 4.0; P.total_loss_pct = 10.0;
  }

//| read key=value lines from MQL5/Files/<file>                        |
bool LoadConfig(string file)
  {
   int h = FileOpen(file, FILE_READ|FILE_TXT|FILE_ANSI);
   if(h == INVALID_HANDLE)
     {
      PrintFormat("[config] cannot open %s (error %d), using built-in defaults", file, GetLastError());
      return false;
     }
   int n = 0;
   while(!FileIsEnding(h))
     {
      string line = FileReadString(h);
      StringTrimLeft(line); StringTrimRight(line);
      if(StringLen(line) == 0 || StringGetCharacter(line, 0) == '#') continue;
      int eq = StringFind(line, "=");
      if(eq <= 0) continue;
      string k = StringSubstr(line, 0, eq);
      string v = StringSubstr(line, eq + 1);
      StringTrimLeft(k); StringTrimRight(k); StringTrimLeft(v); StringTrimRight(v);
      if(k == "pgap_atr") P.pgap_atr = StrToD(v);
      else if(k == "spike_mult") P.spike_mult = StrToD(v);
      else if(k == "sl_mode") P.sl_mode = v;
      else if(k == "use_lowerlow_sl") P.use_lowerlow_sl = StrToI(v);
      else if(k == "swing_depth") P.swing_depth = StrToI(v);
      else if(k == "atr_period") P.atr_period = StrToI(v);
      else if(k == "atr_mult") P.atr_mult = StrToD(v);
      else if(k == "max_sl_atr") P.max_sl_atr = StrToD(v);
      else if(k == "tp_r") P.tp_r = StrToD(v);
      else if(k == "partial_1r") P.partial_1r = StrToI(v);
      else if(k == "be_1r") P.be_1r = StrToI(v);
      else if(k == "entry_immediately") P.entry_immediately = StrToI(v);
      else if(k == "pending_bars") P.pending_bars = StrToI(v);
      else if(k == "limit_offset_atr") P.limit_offset_atr = StrToD(v);
      else if(k == "use_second_entry") P.use_second_entry = StrToI(v);
      else if(k == "second_frac") P.second_frac = StrToD(v);
      else if(k == "second_mult") P.second_mult = StrToD(v);
      else if(k == "second_confirm") P.second_confirm = StrToI(v);
      else if(k == "use_candle_color") P.use_candle_color = StrToI(v);
      else if(k == "use_trend") P.use_trend = StrToI(v);
      else if(k == "max_opposite") P.max_opposite = StrToI(v);
      else if(k == "use_ema") P.use_ema = StrToI(v);
      else if(k == "ema_len") P.ema_len = StrToI(v);
      else if(k == "use_adx") P.use_adx = StrToI(v);
      else if(k == "adx_len") P.adx_len = StrToI(v);
      else if(k == "min_adx") P.min_adx = StrToD(v);
      else if(k == "use_adx_rising") P.use_adx_rising = StrToI(v);
      else if(k == "sr_on") P.sr_on = StrToI(v);
      else if(k == "sr_mode") P.sr_mode = v;
      else if(k == "sr_tf") P.sr_tf = v;
      else if(k == "sr_before") P.sr_before = StrToI(v);
      else if(k == "sr_after") P.sr_after = StrToI(v);
      else if(k == "sr_min_strength") P.sr_min_strength = StrToD(v);
      else if(k == "sr_buffer_atr") P.sr_buffer_atr = StrToD(v);
      else if(k == "sr_cluster") P.sr_cluster = StrToD(v);
      else if(k == "sess_start") P.sess_start = StrToI(v);
      else if(k == "sess_end") P.sess_end = StrToI(v);
      else if(k == "weekday_filter") P.weekday_filter = v;
      else if(k == "risk_pct") P.risk_pct = StrToD(v);
      else if(k == "daily_stop_pct") P.daily_stop_pct = StrToD(v);
      else if(k == "total_loss_pct") P.total_loss_pct = StrToD(v);
      else continue;
      n++;
     }
   FileClose(h);
   PrintFormat("[config] loaded %s: %d keys (cfg: pgap_atr=%.2f sl_mode=%s atr_mult=%.2f tp_r=%.2f "
               "sr_tf=%s sess %02d-%02d filter=%s risk=%.2f%% daily=%.1f%%)",
               file, n, P.pgap_atr, P.sl_mode, P.atr_mult, P.tp_r, P.sr_tf,
               P.sess_start, P.sess_end, P.weekday_filter, P.risk_pct, P.daily_stop_pct);
   return true;
  }

//| Monday 00:00 UTC of the week containing t                          |
datetime WeekStart(datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t, d);
   int dow = d.day_of_week;              // 0 = Sunday
   int back = (dow == 0) ? 6 : dow - 1;  // days since Monday
   return (datetime)(((long)t / 86400 - back) * 86400);
  }

datetime MonthStart(datetime t)
  {
   MqlDateTime d;
   TimeToStruct(t, d);
   d.day = 1; d.hour = 0; d.min = 0; d.sec = 0;
   return StructToTime(d);
  }

//| weekly config reader: rows "YYYY-MM-DD,config_file" in InpWeeklyFile |
void LoadWeeklyConfig(datetime utcNow)
  {
   datetime ws = WeekStart(utcNow);
   if(ws == g_lastWeek) return;
   g_lastWeek = ws;
   if(!InpUseWeeklyFile) return;
   int h = FileOpen(InpWeeklyFile, FILE_READ|FILE_TXT|FILE_ANSI);
   if(h == INVALID_HANDLE)
     {
      PrintFormat("[weekly] no %s, keep current config", InpWeeklyFile);
      return;
     }
   string bestFile = "";
   datetime bestDate = 0;
   while(!FileIsEnding(h))
     {
      string line = FileReadString(h);
      StringTrimLeft(line); StringTrimRight(line);
      if(StringLen(line) == 0 || StringGetCharacter(line, 0) == '#') continue;
      string parts[];
      if(StringSplit(line, ',', parts) < 2) continue;
      string ds = parts[0]; StringTrimLeft(ds); StringTrimRight(ds);
      string fs = parts[1]; StringTrimLeft(fs); StringTrimRight(fs);
      datetime d = StringToTime(ds);
      if(d > 0 && d <= ws && d >= bestDate)
        {
         bestDate = d;
         bestFile = fs;
        }
     }
   FileClose(h);
   if(bestFile != "")
     {
      PrintFormat("[weekly] week %s -> %s", TimeToString(ws, TIME_DATE), bestFile);
      LoadConfig(bestFile);
      hATR = iATR(_Symbol, PERIOD_M5, P.atr_period > 0 ? P.atr_period : 14);
      hEMA = iMA(_Symbol, PERIOD_M5, P.ema_len > 0 ? P.ema_len : 20, 0, MODE_EMA, PRICE_CLOSE);
      hADX = iADX(_Symbol, PERIOD_M5, P.adx_len > 0 ? P.adx_len : 14);
     }
   else
      PrintFormat("[weekly] no row for week %s, keep current config", TimeToString(ws, TIME_DATE));
  }

//+------------------------------------------------------------------+
//| indicator reads for the last closed bar (index 1 of the series)   |
//+------------------------------------------------------------------+
void ReadIndicators()
  {
   double a[];
   ArraySetAsSeries(a, true);
   if(hATR != INVALID_HANDLE && CopyBuffer(hATR, 0, 0, 4, a) >= 4)
     {
      g_atr_sig = a[1];    // bar i (signal bar)
      g_atr_prev = a[2];   // bar i-1
     }
  }

double ReadEMA()
  {
   double e[];
   ArraySetAsSeries(e, true);
   if(hEMA != INVALID_HANDLE && CopyBuffer(hEMA, 0, 0, 4, e) >= 4) return e[2]; // ema[i-1]
   return 0.0;
  }

double ReadADX(int shift)
  {
   double b[];
   ArraySetAsSeries(b, true);
   if(hADX != INVALID_HANDLE && CopyBuffer(hADX, 0, 0, 6, b) >= shift + 1) return b[shift];
   return 0.0;
  }

//+------------------------------------------------------------------+
//| S/R book (simplified, see README)                                  |
//+------------------------------------------------------------------+
int SrPeriodMinutes()
  {
   if(P.sr_tf == "M15") return 15;
   if(P.sr_tf == "H1")  return 60;
   return 5;
  }

double SrMaxAgeDays()
  {
   if(P.sr_tf == "M15") return 10.0;
   if(P.sr_tf == "H1")  return 20.0;
   return 5.0;
  }

double SrStrength(int i, datetime nowBar)
  {
   double sc = 10.0;
   double t = (double)g_srTouch[i];
   sc += MathMin(35.0, MathMax(0.0, t - 1.0) * 12.0);
   double ageDays = (double)(nowBar - g_srBorn[i]) / 86400.0;
   sc += MathMax(0.0, 25.0 * (1.0 - ageDays / SrMaxAgeDays()));
   return sc;
  }

//| build levels from closed SR bars, valid at time "cut" (bar close time) |
void BuildSR(datetime cut, double atr)
  {
   g_srN = 0;
   if(P.sr_on == 0) return;
   ENUM_TIMEFRAMES tf = PERIOD_M5;
   if(P.sr_tf == "M15") tf = PERIOD_M15;
   if(P.sr_tf == "H1")  tf = PERIOD_H1;
   int tfSec = SrPeriodMinutes() * 60;
   int need = 1500;
   MqlRates r[];
   ArraySetAsSeries(r, true);
   int got = CopyRates(_Symbol, tf, 0, need, r);
   if(got < P.sr_before + P.sr_after + 3) return;
   // index 0 is the forming SR bar; find the last SR bar closed at or before cut
   int lastClosed = -1;
   for(int i = 0; i < got; i++)
     {
      if((datetime)(r[i].time + tfSec) <= cut) { lastClosed = i; break; }
     }
   if(lastClosed < 0) return;
   double maxAgeBars = SrMaxAgeDays() * 1440.0 / SrPeriodMinutes();
   double broken = 0.5 * atr;
   // series indexing: larger index = older bar. A pivot at p is confirmed when
   // bar p-after has closed, so p-after must be >= lastClosed.
   for(int p = got - 1 - P.sr_before; p >= lastClosed + P.sr_after; p--)
     {
      // p is the pivot bar index (series), confirmed by bars p-1 .. p-after
      int conf = p - P.sr_after;
      if(conf < lastClosed || conf < 0) continue;
      datetime confTime = (datetime)(r[conf].time + tfSec);
      if(confTime > cut) continue;
      double pivH = r[p].high, pivL = r[p].low;
      bool isH = true, isL = true;
      for(int k = p - P.sr_before; k <= p + P.sr_after; k++)
        {
         if(k < 0 || k >= got) { isH = false; isL = false; break; }
         if(r[k].high > pivH || (r[k].high == pivH && k != p)) isH = false;
         if(r[k].low  < pivL || (r[k].low  == pivL && k != p)) isL = false;
        }
      for(int side = 0; side < 2; side++)
        {
         bool ok = (side == 0) ? isH : isL;
         if(!ok) continue;
         double price = (side == 0) ? pivH : pivL;
         int kind = (side == 0) ? 1 : -1;
         double tol = P.sr_cluster * atr;
         // dead if a close since confirmation broke it or it is too old
         bool dead = false;
         int m = 0;
         for(int k = conf; k >= lastClosed; k--)
           {
            m++;
            if((double)m > maxAgeBars) { dead = true; break; }
            if(kind > 0 && r[k].close > price + broken) { dead = true; break; }
            if(kind < 0 && r[k].close < price - broken) { dead = true; break; }
           }
         if(dead) continue;
         // cluster: ignore a pivot within tolerance of a live level of the same kind
         bool dup = false;
         for(int j = 0; j < g_srN; j++)
            if(g_srK[j] == kind && MathAbs(g_srP[j] - price) <= tol) { dup = true; break; }
         if(dup) continue;
         // distinct touches: count transitions from outside the zone into it
         int touches = 0;
         bool out = true;
         for(int k = conf; k >= lastClosed; k--)
           {
            bool touched = (r[k].low <= price + tol && r[k].high >= price - tol);
            bool outside = (MathAbs(r[k].close - price) > 1.5 * tol);
            if(touched && out) { touches++; out = false; }
            if(outside) out = true;
           }
         if(g_srN >= SR_MAX) continue;
         g_srP[g_srN] = price;
         g_srK[g_srN] = kind;
         g_srTouch[g_srN] = touches;
         g_srTol[g_srN] = tol;
         g_srBorn[g_srN] = confTime;
         g_srOut[g_srN] = true;
         g_srN++;
        }
     }
  }

//| nearest level of kind (+1 resistance / -1 support) strictly between lo and hi |
double SrNearest(int kind, double lo, double hi, datetime nowBar)
  {
   double res = 0.0;
   bool found = false;
   for(int i = 0; i < g_srN; i++)
     {
      if(g_srK[i] != kind) continue;
      double p = g_srP[i];
      if(p <= lo || p >= hi) continue;
      if(SrStrength(i, nowBar) < P.sr_min_strength) continue;
      if(!found) { res = p; found = true; }
      else if(kind > 0) res = MathMin(res, p);
      else res = MathMax(res, p);
     }
   return found ? res : 0.0;
  }

//+------------------------------------------------------------------+
//| position / order helpers                                           |
//+------------------------------------------------------------------+
void FindOpenPosition()
  {
   g_posTicket = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if(PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      g_posTicket = tk;
      return;
     }
  }

bool HasPendingOrder()
  {
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(tk == 0) continue;
      if(OrderGetString(ORDER_SYMBOL) != _Symbol) continue;
      if(OrderGetInteger(ORDER_MAGIC) != InpMagic) continue;
      g_pendingTicket = tk;
      return true;
     }
   return false;
  }

double NormalizeLots(double lots)
  {
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   if(step <= 0) step = 0.01;
   lots = MathFloor(lots / step + 1e-9) * step;
   if(lots < vmin) lots = vmin;
   if(lots > vmax) lots = vmax;
   return NormalizeDouble(lots, 2);
  }

//+------------------------------------------------------------------+
//| daily / monthly / total checks                                     |
//+------------------------------------------------------------------+
void CheckAccountRules(datetime utcNow)
  {
   datetime dk = (datetime)(((long)utcNow / 86400) * 86400);
   if(dk != g_dayKey)
     {
      g_dayKey = dk;
      g_dayStartBalance = AccountInfoDouble(ACCOUNT_BALANCE);
      g_dayStartEquity = AccountInfoDouble(ACCOUNT_EQUITY);
      g_dayHalted = false;
     }
   if(P.daily_stop_pct > 0 && g_dayStartBalance > 0)
     {
      double eq = AccountInfoDouble(ACCOUNT_EQUITY);
      if(eq <= g_dayStartBalance * (1.0 - P.daily_stop_pct / 100.0))
        {
         if(!g_dayHalted)
            PrintFormat("[daily] loss limit reached: equity %.2f vs day start %.2f -> no new entries today",
                        eq, g_dayStartBalance);
         g_dayHalted = true;
        }
     }
   datetime mk = MonthStart(utcNow);
   if(mk != g_lastMonth)
     {
      g_lastMonth = mk;
      double bal = AccountInfoDouble(ACCOUNT_BALANCE);
      if(bal > InpStartBalance)
         PrintFormat("[month] profit %.2f above start %.2f: withdraw the profit and reset the balance to %.2f "
                     "(new prop rule). The EA cannot withdraw money; the 10%% floor is %.2f.",
                     bal - InpStartBalance, InpStartBalance, InpStartBalance,
                     InpStartBalance * (1.0 - P.total_loss_pct / 100.0));
     }
  }

bool TotalFloorBreached()
  {
   if(P.total_loss_pct <= 0) return false;
   double floor = InpStartBalance * (1.0 - P.total_loss_pct / 100.0);
   return AccountInfoDouble(ACCOUNT_EQUITY) < floor;
  }

//+------------------------------------------------------------------+
//| manage the open position: partial at 1R and break-even           |
//+------------------------------------------------------------------+
void ManagePosition()
  {
   FindOpenPosition();
   if(g_posTicket == 0) return;
   if(!PositionSelectByTicket(g_posTicket)) return;
   long type = PositionGetInteger(POSITION_TYPE);
   double vol = PositionGetDouble(POSITION_VOLUME);
   double open = PositionGetDouble(POSITION_PRICE_OPEN);
   double sl = PositionGetDouble(POSITION_SL);
   double tp = PositionGetDouble(POSITION_TP);
   double volMin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   // 1R level from the stored risk of the trade
   if(P.partial_1r == 1 && !g_partialDone && g_pendRisk > 0 && vol > volMin * 1.01)
     {
      double lvl = (type == POSITION_TYPE_BUY) ? open + g_pendRisk : open - g_pendRisk;
      bool hit = (type == POSITION_TYPE_BUY) ? (bid >= lvl) : (ask <= lvl);
      if(hit)
        {
         double half = NormalizeLots(vol * 0.5);
         if(half >= volMin && half < vol)
           {
            if(trade.PositionClosePartial(g_posTicket, half))
              {
               g_partialDone = true;
               PrintFormat("[manage] partial 50%% at 1R, ticket %I64u", g_posTicket);
               if(P.be_1r == 1)
                 {
                  double newSL = open;
                  if(trade.PositionModify(g_posTicket, newSL, tp)) g_beDone = true;
                 }
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| signal evaluation on the last closed M5 bar                        |
//+------------------------------------------------------------------+
bool CheckSignal(int &dir, double &entry, double &sl, double &tp, double &risk, datetime utcNow)
  {
   dir = 0;
   MqlRates r[];
   ArraySetAsSeries(r, true);
   if(CopyRates(_Symbol, PERIOD_M5, 0, 300, r) < 40) return false;
   // r[0] forming, r[1] signal bar i, r[2] = i-1, r[3] = i-2, r[4] = i-3
   datetime sigTime = r[1].time;
   MqlDateTime sd;
   TimeToStruct(sigTime, sd);
   // session (UTC, signal bar hour) and Mon-Fri filter
   if(!(P.sess_end <= P.sess_start) && !(sd.hour >= P.sess_start && sd.hour < P.sess_end)) return false;
   if(P.weekday_filter == "mon_fri" && (sd.day_of_week == 0 || sd.day_of_week == 6)) return false;
   if(P.weekday_filter == "no_friday" && sd.day_of_week == 5) return false;
   if(P.weekday_filter == "no_monday" && sd.day_of_week == 1) return false;

   ReadIndicators();
   double atrS = (g_atr_sig > 0) ? g_atr_sig : 1.0;
   double atrP = (g_atr_prev > 0) ? g_atr_prev : atrS;
   double pgap = P.pgap_atr * atrS;
   double c1 = r[2].close, c2 = r[3].close, c3 = r[4].close;
   double o1 = r[2].open,  o2 = r[3].open,  o3 = r[4].open;
   double l1 = r[2].low,   l2 = r[3].low,   l3 = r[4].low;
   double h1 = r[2].high,  h2 = r[3].high,  h3 = r[4].high;

   bool condB = (c1 > c2 && o1 > o2 && c2 > c3 && o2 > o3 &&
                 l1 > h3 + pgap &&
                 (c2 - o2) > P.spike_mult * (c1 - o1) &&
                 (c2 - o2) > P.spike_mult * (c3 - o3) &&
                 l2 > l3 && l1 > l2);
   bool condS = (c1 < c2 && o1 < o2 && c2 < c3 && o2 < o3 &&
                 h1 < l3 - pgap &&
                 (o2 - c2) > P.spike_mult * (o1 - c1) &&
                 (o2 - c2) > P.spike_mult * (o3 - c3) &&
                 h2 < h3 && h1 < h2);
   if(P.use_candle_color == 1)
     {
      condB = condB && (c3 > o3 && c2 > o2 && c1 > o1);
      condS = condS && (c3 < o3 && c2 < o2 && c1 < o1);
     }
   // counter-trend bars ending at the signal bar (same definition as Python)
   int cb = 0, cs = 0;
   for(int k = 1; k < 200; k++)
     {
      if(r[k].high <= r[k + 1].high) cb++; else break;
     }
   for(int k = 1; k < 200; k++)
     {
      if(r[k].low >= r[k + 1].low) cs++; else break;
     }
   bool tb = (P.use_trend == 0) || (cb <= P.max_opposite);
   bool ts = (P.use_trend == 0) || (cs <= P.max_opposite);
   bool eb = true, es = true;
   if(P.use_ema == 1)
     {
      double e1 = ReadEMA();
      eb = (l1 > e1);
      es = (h1 < e1);
     }
   bool aok = true;
   if(P.use_adx == 1)
     {
      double a1 = ReadADX(2);   // adx[i-1]
      double a2 = ReadADX(3);   // adx[i-2]
      aok = (a1 >= P.min_adx) && (P.use_adx_rising == 0 || a1 > a2);
     }
   if(!(condB && tb && eb && aok)) condB = false;
   if(!(condS && ts && es && aok)) condS = false;
   if(!condB && !condS) return false;

   dir = condB ? 1 : -1;
   double off = P.limit_offset_atr * atrP;
   entry = (dir > 0) ? (l1 - off) : (h1 + off);
   if(P.sl_mode == "atr")
      sl = (dir > 0) ? entry - P.atr_mult * atrP : entry + P.atr_mult * atrP;
   else
     {
      // swing stop: nearest swing low/high at or before bar-3, depth 3..swing_depth
      double sw = (dir > 0) ? l3 : h3;
      if(P.use_lowerlow_sl == 1)
        {
         bool found = false;
         int depth = MathMax(3, P.swing_depth);
         for(int k = 3; k <= depth && k + 1 < 290; k++)
           {
            if(!found && dir > 0 && r[k].low < r[k + 1].low && r[k].low < r[k - 1].low)
              { sw = r[k].low; found = true; }
            if(!found && dir < 0 && r[k].high > r[k + 1].high && r[k].high > r[k - 1].high)
              { sw = r[k].high; found = true; }
           }
        }
      sl = sw;
     }
   risk = (dir > 0) ? (entry - sl) : (sl - entry);
   if(risk <= 0 || risk > P.max_sl_atr * atrP) return false;
   tp = (dir > 0) ? entry + P.tp_r * risk : entry - P.tp_r * risk;

   // S/R path filter on the closed SR bars up to the signal bar close
   if(P.sr_on == 1)
     {
      datetime cut = sigTime + 300;   // signal bar close time
      BuildSR(cut, atrP);
      double buf = P.sr_buffer_atr * atrP;
      double lv = (dir > 0) ? SrNearest(1, entry + buf, tp, cut) : SrNearest(-1, tp, entry - buf, cut);
      if(lv > 0)
        {
         if(P.sr_mode == "block") return false;
         double cap = (dir > 0) ? lv - buf : lv + buf;
         double rr = MathAbs(cap - entry) / risk;
         if(rr < 0.25) return false;
         tp = cap;
        }
     }
   // spread guard
   double spread = (SymbolInfoDouble(_Symbol, SYMBOL_ASK) - SymbolInfoDouble(_Symbol, SYMBOL_BID));
   if(InpMaxSpreadUsd > 0 && spread > InpMaxSpreadUsd) return false;
   return true;
  }

//+------------------------------------------------------------------+
//| place a pending limit order with SL/TP and risk-based lot size    |
//+------------------------------------------------------------------+
bool PlaceOrder(int dir, double entry, double sl, double tp, double risk, datetime utcNow)
  {
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq <= 0 || risk <= 0) return false;
   double lots = NormalizeLots((eq * P.risk_pct / 100.0) / risk);
   if(lots <= 0) return false;
   ENUM_ORDER_TYPE otype = (dir > 0) ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT;
   double margin = 0.0;
   if(!OrderCalcMargin(otype, _Symbol, lots, entry, margin)) return false;
   double freeMargin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   if(margin > freeMargin)
     {
      PrintFormat("[margin] skip trade: margin %.2f > free margin %.2f (lots %.2f, leverage 1:%.0f)",
                  margin, freeMargin, lots, InpLeverage);
      return false;
     }
   int expiryBars = (P.entry_immediately == 1) ? 1 : MathMax(1, P.pending_bars);
   datetime expire = utcNow + (datetime)(expiryBars * 300);
   bool ok = false;
   if(dir > 0)
      ok = trade.BuyLimit(lots, NormalizeDouble(entry, 2), _Symbol, NormalizeDouble(sl, 2),
                          NormalizeDouble(tp, 2), ORDER_TIME_SPECIFIED, expire, InpComment);
   else
      ok = trade.SellLimit(lots, NormalizeDouble(entry, 2), _Symbol, NormalizeDouble(sl, 2),
                           NormalizeDouble(tp, 2), ORDER_TIME_SPECIFIED, expire, InpComment);
   if(!ok)
     {
      PrintFormat("[order] limit order failed: retcode %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
      return false;
     }
   g_pendingTicket = trade.ResultOrder();
   g_sigTime = r_sigTime(utcNow);
   g_pendEntry = entry;
   g_pendSL = sl;
   g_pendTP = tp;
   g_pendRisk = risk;
   g_pendLots = lots;
   g_pendDir = dir;
   g_pendBars = expiryBars;
   g_partialDone = false;
   g_beDone = false;
   g_secondDone = false;
   PrintFormat("[order] %s limit %.2f lots %.2f SL %.2f TP %.2f risk %.2f USD (margin %.2f of %.2f, %.1f%% used)",
               dir > 0 ? "BUY" : "SELL", entry, lots, sl, tp, risk, margin, eq, margin / eq * 100.0);
   return true;
  }

datetime r_sigTime(datetime utcNow)
  {
   return (datetime)(((long)utcNow / 300) * 300);
  }

//+------------------------------------------------------------------+
//| delete the pending order when it was not filled in time           |
//+------------------------------------------------------------------+
void CancelStalePending(datetime utcNow)
  {
   if(!HasPendingOrder()) return;
   if(g_pendingTicket == 0) return;
   if(!OrderSelect(g_pendingTicket)) return;
   datetime setup = OrderGetInteger(ORDER_TIME_SETUP);
   int mins = (int)((utcNow - setup) / 60);
   if(mins >= g_pendBars * 5)
     {
      if(trade.OrderDelete(g_pendingTicket))
         PrintFormat("[order] pending order %I64u expired after %d bars", g_pendingTicket, g_pendBars);
      g_pendingTicket = 0;
     }
  }

//+------------------------------------------------------------------+
//| Expert initialization                                              |
//+------------------------------------------------------------------+
int OnInit()
  {
   Defaults();
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePts);
   trade.SetTypeFillingBySymbol(_Symbol);
   LoadConfig(InpConfigFile);
   datetime utcNow = TimeTradeServer() - InpServerToUtc * 3600;
   LoadWeeklyConfig(utcNow);
   hATR = iATR(_Symbol, PERIOD_M5, P.atr_period > 0 ? P.atr_period : 14);
   hEMA = iMA(_Symbol, PERIOD_M5, P.ema_len > 0 ? P.ema_len : 20, 0, MODE_EMA, PRICE_CLOSE);
   hADX = iADX(_Symbol, PERIOD_M5, P.adx_len > 0 ? P.adx_len : 14);
   if(hATR == INVALID_HANDLE || hEMA == INVALID_HANDLE || hADX == INVALID_HANDLE)
     {
      Print("indicator handle failed");
      return INIT_FAILED;
     }
   g_dayKey = 0;
   g_lastMonth = 0;
   g_lastWeek = 0;
   PrintFormat("[init] %s %s magic %I64d start %.2f leverage 1:%.0f server-UTC %+d h",
               _Symbol, EnumToString(_Period), InpMagic, InpStartBalance, InpLeverage, InpServerToUtc);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(hATR != INVALID_HANDLE) IndicatorRelease(hATR);
   if(hEMA != INVALID_HANDLE) IndicatorRelease(hEMA);
   if(hADX != INVALID_HANDLE) IndicatorRelease(hADX);
  }

//+------------------------------------------------------------------+
//| Expert tick                                                        |
//+------------------------------------------------------------------+
void OnTick()
  {
   datetime utcNow = TimeTradeServer() - InpServerToUtc * 3600;
   CheckAccountRules(utcNow);
   LoadWeeklyConfig(utcNow);
   ManagePosition();

   // new M5 bar?
   datetime bt = iTime(_Symbol, PERIOD_M5, 0);
   if(bt == 0 || bt == g_lastBarTime) return;
   g_lastBarTime = bt;
   CancelStalePending(utcNow);

   // a new bar just opened: the signal bar is the bar that just closed
   FindOpenPosition();
   if(g_posTicket != 0) return;
   if(HasPendingOrder()) return;
   if(g_dayHalted) return;
   if(TotalFloorBreached())
     {
      Print("[floor] equity below the static 10% floor: no new entries");
      return;
     }
   // SGB: crypto trading is forbidden when the global market is closed
   // (Saturday and Sunday). Delete any pending order and do not enter.
   MqlDateTime utcDt;
   TimeToStruct(utcNow, utcDt);
   if(utcDt.day_of_week == 0 || utcDt.day_of_week == 6)
     {
      if(HasPendingOrder() && g_pendingTicket != 0 && OrderSelect(g_pendingTicket))
        {
         if(trade.OrderDelete(g_pendingTicket))
           {
            PrintFormat("[weekend] pending order %I64u cancelled: no crypto entries Sat/Sun", g_pendingTicket);
            g_pendingTicket = 0;
           }
        }
      return;
     }
   int dir = 0;
   double entry = 0, sl = 0, tp = 0, risk = 0;
   if(!CheckSignal(dir, entry, sl, tp, risk, utcNow)) return;
   PlaceOrder(dir, entry, sl, tp, risk, utcNow);
  }
//+------------------------------------------------------------------+
