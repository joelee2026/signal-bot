//+------------------------------------------------------------------+
//| GoldHunter_Predictor_Master_Exporter.mq5                         |
//| Separate research feed; does not change the reverse-copy feed.  |
//| Exports explicit grid-parent links from POSITION_COMMENT.        |
//+------------------------------------------------------------------+
#property strict
#property version "1.00"
#property description "GoldHunter predictor master snapshot exporter; no trading."

input string OutputFileName = "GOLDHUNTER_Predictor_Master.csv";
input int PublishIntervalMs = 250;
input string SymbolFilter = "XAUUSD";
input long MasterMagicFilter = 1982;
input string GridCommentPrefix = "grid_";

struct ExportPosition
{
   ulong ticket;
   ulong identifier;
   ulong parent_ticket;
   ulong root_ticket;
   string symbol;
   string comment;
   int type;
   double volume;
   double open_price;
   long magic;
   datetime open_time;
   bool is_grid;
};

ExportPosition rows[];

bool ParseGridParent(const string comment, ulong &parent)
{
   parent = 0;
   int plen = StringLen(GridCommentPrefix);
   if(plen <= 0 || StringFind(comment, GridCommentPrefix) != 0)
      return false;

   string tail = StringSubstr(comment, plen);
   if(StringLen(tail) == 0)
      return false;

   // Require the entire suffix to be numeric: reject grid_123abc, grid_123_extra, etc.
   for(int i = 0; i < StringLen(tail); i++)
   {
      ushort ch = StringGetCharacter(tail, i);
      if(ch < '0' || ch > '9')
         return false;
   }

   parent = (ulong)StringToInteger(tail);
   return (parent > 0);
}

void SortByOpenTime()
{
   for(int i = 0; i < ArraySize(rows)-1; i++)
      for(int j = i+1; j < ArraySize(rows); j++)
         if(rows[j].open_time < rows[i].open_time)
         {
            ExportPosition t = rows[i];
            rows[i] = rows[j];
            rows[j] = t;
         }
}

void PublishSnapshot()
{
   ArrayResize(rows, 0);
   for(int i = PositionsTotal()-1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || !PositionSelectByTicket(ticket))
         continue;

      string symbol = PositionGetString(POSITION_SYMBOL);
      long magic = PositionGetInteger(POSITION_MAGIC);
      if(SymbolFilter != "" && symbol != SymbolFilter)
         continue;
      if(MasterMagicFilter >= 0 && magic != MasterMagicFilter)
         continue;

      int n = ArraySize(rows);
      ArrayResize(rows, n+1);
      rows[n].ticket = ticket;
      rows[n].identifier = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      rows[n].symbol = symbol;
      rows[n].type = (int)PositionGetInteger(POSITION_TYPE);
      rows[n].volume = PositionGetDouble(POSITION_VOLUME);
      rows[n].open_price = PositionGetDouble(POSITION_PRICE_OPEN);
      rows[n].magic = magic;
      rows[n].open_time = (datetime)PositionGetInteger(POSITION_TIME);
      rows[n].comment = PositionGetString(POSITION_COMMENT);
      rows[n].is_grid = ParseGridParent(rows[n].comment, rows[n].parent_ticket);
      rows[n].root_ticket = rows[n].is_grid ? rows[n].parent_ticket : rows[n].ticket;
   }

   SortByOpenTime();

   // Write a separate predictor file. The existing slave-consumed CSV is untouched.
   int h = FileOpen(OutputFileName,
      FILE_WRITE|FILE_CSV|FILE_COMMON|FILE_ANSI|FILE_SHARE_READ|FILE_SHARE_WRITE, ';');
   if(h == INVALID_HANDLE)
   {
      Print("Predictor exporter FileOpen failed: ", GetLastError());
      return;
   }

   // Export both broker server time and this terminal machine time.\n   // The Python adapter uses their delta to align timestamps with the VPS clock.\n   FileWrite(h, "SNAPSHOT", (string)((long)TimeCurrent()), (string)ArraySize(rows), (string)((long)TimeLocal()));
   for(int i = 0; i < ArraySize(rows); i++)
   {
      // Keep CSV records single-line and protect the semicolon delimiter.
      StringReplace(rows[i].comment, ";", "_");
      StringReplace(rows[i].comment, "\r", " ");
      StringReplace(rows[i].comment, "\n", " ");
      FileWrite(h,
         (string)rows[i].ticket,
         (string)rows[i].identifier,
         rows[i].symbol,
         (string)rows[i].type,
         DoubleToString(rows[i].volume, 8),
         DoubleToString(rows[i].open_price, 8),
         (string)rows[i].magic,
         (string)((long)rows[i].open_time),
         rows[i].comment,
         (rows[i].is_grid ? "1" : "0"),
         (string)rows[i].parent_ticket,
         (string)rows[i].root_ticket
      );
   }
   FileFlush(h);
   FileClose(h);
}

int OnInit()
{
   EventSetMillisecondTimer(MathMax(50, PublishIntervalMs));
   PublishSnapshot();
   Print("GoldHunter predictor exporter started. Separate file; no trading.");
   return INIT_SUCCEEDED;
}

void OnTimer() { PublishSnapshot(); }
void OnTick() { }
void OnDeinit(const int reason) { EventKillTimer(); }
//+------------------------------------------------------------------+
