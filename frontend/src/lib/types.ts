export type Timeframe = "1m" | "5m" | "15m" | "1h" | "1D";
export type ScanTimeframe = Timeframe | "1W" | "1M";
export type Direction = "LONG" | "SHORT";
export type LogicOp = "AND" | "OR";
export type CompareOp = ">" | "<" | ">=" | "<=" | "CROSS_ABOVE" | "CROSS_BELOW";
export type IndicatorName =
  | "SMA"
  | "EMA"
  | "WMA"
  | "RSI"
  | "MACD"
  | "SUPERTREND"
  | "BBANDS"
  | "VOLUME"
  | "VOLUME_SMA"
  | "ADX"
  | "ATR"
  | "STOCH"
  | "WILLR"
  | "CCI"
  | "VWAP"
  | "MAX"
  | "MIN"
  | "RANGE"
  | "BODY"
  | "PCT_CHANGE"
  | "BODY_PCT"
  | "HL2"
  | "HLC3"
  | "OHLC4"
  | "TMA"
  | "RMA"
  | "TEMA"
  | "HMA"
  | "VWMA"
  | "STD"
  | "SUM"
  | "OBV"
  | "ACC_DIST"
  | "FORCE_INDEX"
  | "AROON_UP"
  | "AROON_DOWN"
  | "AROON_OSC"
  | "ICHIMOKU_BASE"
  | "ICHIMOKU_CONVERSION"
  | "ICHIMOKU_SPAN_A"
  | "ICHIMOKU_SPAN_B"
  | "ICHIMOKU_CLOUD_TOP"
  | "ICHIMOKU_CLOUD_BOTTOM"
  | "BB_PCT"
  | "GREEN_CANDLE"
  | "RED_CANDLE"
  | "DOJI"
  | "GRAVESTONE_DOJI"
  | "HAMMER"
  | "INVERTED_HAMMER"
  | "THREE_WHITE_SOLDIERS"
  | "THREE_BLACK_CROWS";
export type PriceName = "OPEN" | "HIGH" | "LOW" | "CLOSE" | "VOLUME";
export type PriceSource = "OPEN" | "HIGH" | "LOW" | "CLOSE" | "VOLUME" | "RANGE" | "HL2" | "HLC3" | "OHLC4";
export type IndicatorField =
  | "value"
  | "macd"
  | "signal"
  | "hist"
  | "upper"
  | "mid"
  | "lower"
  | "direction"
  | "k"
  | "d"
  | "base"
  | "conversion"
  | "span_a"
  | "span_b"
  | "cloud_top"
  | "cloud_bottom";

export type IndicatorOperand = {
  type: "indicator";
  name: IndicatorName;
  period?: number | null;
  fast?: number | null;
  slow?: number | null;
  signal?: number | null;
  multiplier?: number | null;
  std_dev?: number | null;
  field?: IndicatorField;
  source?: PriceSource | null;
  offset?: number;
};

export type PriceOperand = {
  type: "price";
  name: PriceName;
  offset?: number;
};

export type ConstantOperand = {
  type: "constant";
  value: number;
};

export type MathOp = "+" | "-" | "*" | "/" | "abs" | "min" | "max" | "greatest" | "least" | "ceil" | "floor" | "round" | "square" | "sqrt" | "log" | "log10";

export type FundamentalField =
  | "EPS"
  | "PE"
  | "MARKET_CAP"
  | "BOOK_VALUE"
  | "PB"
  | "DIVIDEND_YIELD"
  | "REVENUE"
  | "NET_INCOME"
  | "REVENUE_YOY_PCT"
  | "NET_INCOME_YOY_PCT";

export type MathOperand = {
  type: "math";
  left: Operand;
  operator: MathOp;
  right?: Operand | null;
  offset?: number;
};

export type FundamentalOperand = {
  type: "fundamental";
  field: FundamentalField;
};

export type Operand = IndicatorOperand | PriceOperand | ConstantOperand | FundamentalOperand | MathOperand;

export type Condition = {
  left_operand: Operand;
  operator: CompareOp;
  right_operand: Operand;
};

export type RuleGroup = {
  logic: LogicOp;
  conditions: Condition[];
};

export type RiskConfig = {
  stop_loss_pct: number;
  target_profit_pct: number;
  trailing_sl_pct?: number | null;
  capital_per_trade: number;
  brokerage_pct: number;
};

export type StrategyDefinition = {
  name: string;
  symbols: string[];
  timeframe: Timeframe;
  direction: Direction;
  entry_rules: RuleGroup;
  exit_rules?: RuleGroup | null;
  risk: RiskConfig;
};

export type StrategyRecord = {
  id: number;
  name: string;
  definition: StrategyDefinition;
  created_at: string;
  updated_at: string;
};

export type StrategyTemplate = {
  id: string;
  label: string;
  definition: StrategyDefinition;
};

export type Candle = {
  time: number;
  timestamp?: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type Marker = {
  time: number;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowUp" | "arrowDown" | "circle" | "square";
  text: string;
};

export type OverlayPoint = { time: number; value: number };

export type BacktestMetrics = {
  net_pnl: number;
  return_pct: number;
  win_rate: number;
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  max_drawdown_pct: number;
  profit_factor: number;
  max_gain: number;
  max_loss: number;
  avg_gain: number;
  avg_loss: number;
  ending_equity: number;
  starting_capital: number;
};

export type EquityPoint = {
  timestamp: string;
  time: number;
  equity: number;
  drawdown: number;
};

export type TradeRow = {
  symbol: string;
  direction: Direction;
  entry_time: string;
  exit_time: string;
  entry_ts: number;
  exit_ts: number;
  entry_price: number;
  exit_price: number;
  qty: number;
  pnl: number;
  brokerage: number;
  exit_reason: string;
};

export type BacktestResult = {
  id?: number;
  strategy_id?: number | null;
  strategy_name: string;
  symbol: string;
  symbols: string[];
  timeframe: Timeframe;
  direction: Direction;
  metrics: BacktestMetrics;
  equity_curve: EquityPoint[];
  trades: TradeRow[];
  candles: Candle[];
  markers: Marker[];
  per_symbol: { symbol: string; metrics: BacktestMetrics; trade_count: number }[];
  created_at?: string;
};

export type Watchlist = {
  id: number;
  name: string;
  description: string;
  symbols: string[];
};

export type Basket = {
  id: string;
  symbols: string[];
  count: number;
};

export type ScanRow = {
  symbol: string;
  matched: boolean;
  open?: number;
  high?: number;
  low?: number;
  close?: number;
  ltp: number;
  change_pct: number;
  volume: number;
  rsi?: number | null;
  sma20?: number | null;
  high_52w?: number;
  low_52w?: number;
  timestamp: string;
  conditions: {
    left: unknown;
    operator: CompareOp;
    right: unknown;
    passed: boolean;
  }[];
};

export type ScanDefinition = {
  name: string;
  timeframe: ScanTimeframe;
  filters: RuleGroup;
};

export type ScanPreset = {
  id: string;
  label: string;
  group: string;
  scan: ScanDefinition;
};

export type SavedScan = {
  id: number;
  name: string;
  scan: ScanDefinition;
  updated_at: string;
};

export type ScanResult = {
  timeframe: ScanTimeframe;
  strategy: string;
  scanned: number;
  matched: number;
  results: ScanRow[];
  all: ScanRow[];
  errors: { symbol: string; message: string }[];
};

export type Technicals = {
  symbol: string;
  timeframe: Timeframe;
  ltp: number;
  change_pct: number;
  candles: Candle[];
  overlays: {
    ema20: OverlayPoint[];
    ema50: OverlayPoint[];
    rsi: OverlayPoint[];
    supertrend: OverlayPoint[];
  };
  summary: {
    gauge: "BUY" | "SELL" | "NEUTRAL";
    score: number;
    buys: number;
    sells: number;
    neutrals: number;
    votes: { name: string; value: number; signal: "BUY" | "SELL" | "NEUTRAL" }[];
  };
  multi_timeframe: {
    timeframe: string;
    close: number;
    sma20: number | null;
    ema20: number | null;
    rsi14: number | null;
    trend: "UP" | "DOWN";
  }[];
  pivots: Record<string, number> | null;
  option_chain?: unknown;
  option_chain_error?: string;
};

export type PaperDeployment = {
  id: number;
  strategy_id: number;
  name: string;
  status: string;
  capital: number;
  started_at: string;
  stopped_at: string | null;
  open_positions: number;
  closed_trades: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_pnl: number;
  positions?: PaperPosition[];
};

export type PaperPosition = {
  id: number;
  deployment_id: number;
  symbol: string;
  direction: Direction;
  qty: number;
  entry_price: number;
  entry_ts: number;
  stop_loss: number;
  target: number;
  trailing_sl: number | null;
  last_price: number | null;
  unrealized_pnl: number;
  is_open: boolean;
};

export type PaperTrade = {
  id: number;
  deployment_id: number;
  symbol: string;
  direction: Direction;
  qty: number;
  entry_ts: number;
  exit_ts: number;
  entry_price: number;
  exit_price: number;
  pnl: number;
  brokerage: number;
  exit_reason: string;
};

export type PaperAlert = {
  id: number;
  deployment_id?: number | null;
  level: string;
  message: string;
  created_at: string;
};

export type PaperDashboard = {
  active_deployments: number;
  total_pnl: number;
  deployments: PaperDeployment[];
  alerts: PaperAlert[];
};

export type CacheSeries = {
  symbol: string;
  timeframe: string;
  bars: number;
  start: string;
  end: string;
};

export type ChartMatchConfig = {
  root_path: string;
  recursive: boolean;
  local_only: boolean;
  max_candidates: number;
  updated_at?: string | null;
  is_index_ready?: boolean;
  indexed_file_count?: number;
  indexed_at?: string | null;
  indexed_root_path?: string | null;
};

export type ChartMatchIndexStats = {
  total_indexed: number;
  added: number;
  updated: number;
  removed: number;
  skipped: number;
  is_index_ready?: boolean;
  indexed_file_count?: number;
  indexed_at?: string | null;
};

export type ChartMatchResult = {
  image_id?: number | null;
  file_path: string;
  file_name: string;
  score: number;
  distance: number;
  width?: number | null;
  height?: number | null;
  mtime_ns: number;
};

export type ChartMatchQueryResponse = {
  query_file: string;
  top_k: number;
  min_score: number;
  indexed_images: number;
  matches: ChartMatchResult[];
  message?: string | null;
};
