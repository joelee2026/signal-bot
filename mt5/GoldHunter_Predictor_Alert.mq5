//+------------------------------------------------------------------+
//| GoldHunter_Predictor_Alert.mq5                                   |
//| MT5 signal bridge for the Python-trained GoldHunter predictor.   |
//| Reads BLUE/RED/SKIP signal files; does NOT trade or alter orders. |
//+------------------------------------------------------------------+
#property strict
#property version   "1.00"
#property description "GoldHunter BLUE/RED/SKIP research alert bridge. No auto trading."

input string InpSignalFile       = "goldhunter_signal.txt"; // MQL5/Files
input int    InpPollMilliseconds = 250; // 250 ms file polling; alert delivery still depends on OS/network
input bool   InpPopupAlert       = true;
input bool   InpPushNotification = false; // configure MT5 Notifications first
input bool   InpSoundAlert       = true;
input string InpSoundFile        = "alert.wav";
input bool   InpShowPanel        = true;

string   g_last_signal_id = "";

string   g_last_message = "Waiting for GoldHunter predictor...";
string   g_object_prefix = "GH_PREDICTOR_";
string   g_seen_file = "goldhunter_last_signal_id.txt";

// Expected file format (UTF-8 text, one key=value per line):
// id=unique-basket-checkpoint-id
// symbol=XAUUSD
// basket_id=GH-12345
// direction=BUY
// checkpoint=5
// signal=RED
// blue_score=0.2314
// red_threshold=0.2500
// blue_threshold=0.7500
// decision_time=2026-12-08 18:30:00
// model=goldhunter_m5
// status=EXPERIMENTAL_RESEARCH_ONLY

string TrimValue(string value)
{
   StringTrimLeft(value);
   StringTrimRight(value);
   return value;
}

bool ReadSignal(string &signal_id, string &message, string &signal)
{
   int handle = FileOpen(InpSignalFile, FILE_READ|FILE_TXT|FILE_ANSI|FILE_SHARE_READ|FILE_SHARE_WRITE);
   if(handle == INVALID_HANDLE)
      return false;

   string values[];
   ArrayResize(values, 0);
   while(!FileIsEnding(handle))
   {
      string line = TrimValue(FileReadString(handle));
      if(line == "")
         continue;
      int sep = StringFind(line, "=");
      if(sep <= 0)
         continue;
      string key = TrimValue(StringSubstr(line, 0, sep));
      string val = TrimValue(StringSubstr(line, sep+1));
      int n = ArraySize(values);
      ArrayResize(values, n+2);
      values[n] = key;
      values[n+1] = val;
   }
   FileClose(handle);

   string symbol="", basket="", direction="", checkpoint="", score="";
   string decision="", model="", status="", red_cut="", blue_cut="";
   signal=""; signal_id="";
   for(int i=0; i<ArraySize(values); i+=2)
   {
      string k=values[i], v=values[i+1];
      if(k=="id") signal_id=v;
      else if(k=="symbol") symbol=v;
      else if(k=="basket_id") basket=v;
      else if(k=="direction") direction=v;
      else if(k=="checkpoint") checkpoint=v;
      else if(k=="signal") signal=v;
      else if(k=="blue_score") score=v;
      else if(k=="decision_time") decision=v;
      else if(k=="model") model=v;
      else if(k=="status") status=v;
      else if(k=="red_threshold") red_cut=v;
      else if(k=="blue_threshold") blue_cut=v;
   }

   if(signal_id=="" || basket=="" || signal=="")
      return false;
   if(signal!="BLUE" && signal!="RED" && signal!="SKIP")
      return false;
   if(status!="EXPERIMENTAL_RESEARCH_ONLY")
      return false;

   message = "GoldHunter " + signal + "\n"
             + "Symbol: " + symbol + "\n"
             + "Basket: " + basket + "\n"
             + "Master direction: " + direction + "\n"
             + "Checkpoint: L1+" + checkpoint + "m\n"
             + "BLUE score: " + score + "\n"
             + "RED cutoff: " + red_cut + " | BLUE cutoff: " + blue_cut + "\n"
             + "Decision time: " + decision + "\n"
             + "Model: " + model + "\n\n"
             + "Research alert only. Not a calibrated probability or trade instruction. No orders are placed.";
   return true;
}

void DrawPanel()
{
   if(!InpShowPanel)
      return;

   string name=g_object_prefix+"PANEL";
   if(ObjectFind(0,name)<0)
   {
      ObjectCreate(0,name,OBJ_LABEL,0,0,0);
      ObjectSetInteger(0,name,OBJPROP_CORNER,CORNER_LEFT_UPPER);
      ObjectSetInteger(0,name,OBJPROP_XDISTANCE,12);
      ObjectSetInteger(0,name,OBJPROP_YDISTANCE,20);
      ObjectSetInteger(0,name,OBJPROP_FONTSIZE,10);
      ObjectSetString(0,name,OBJPROP_FONT,"Arial");
   }
   ObjectSetString(0,name,OBJPROP_TEXT,g_last_message);
}

string LoadLastSignalId()
{
   int h=FileOpen(g_seen_file,FILE_READ|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE) return "";
   string value=TrimValue(FileReadString(h));
   FileClose(h);
   return value;
}

void SaveLastSignalId(string value)
{
   int h=FileOpen(g_seen_file,FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(h==INVALID_HANDLE)
   {
      Print("GoldHunter: could not persist last signal ID.");
      return;
   }
   FileWriteString(h,value);
   FileClose(h);
}

void CheckSignal()
{
   string id, msg, signal;
   if(!ReadSignal(id,msg,signal))
      return;
   if(id==g_last_signal_id)
      return;

   g_last_signal_id=id;
   SaveLastSignalId(id);
   g_last_message=msg;
   Print(msg);
   if(InpPopupAlert)
      Alert(msg);
   if(InpSoundAlert && signal!="SKIP")
      PlaySound(InpSoundFile);
   if(InpPushNotification)
   {
      // Push notifications are limited in length; send a compact version.
      string compact="GoldHunter "+signal+" | "+_Symbol+" | "+id;
      if(!SendNotification(compact))
         Print("GoldHunter: push notification failed. Check MT5 notification settings.");
   }
   DrawPanel();
}

int OnInit()
{
   if(InpPollMilliseconds<100)
      return INIT_PARAMETERS_INCORRECT;
   if(!EventSetMillisecondTimer(InpPollMilliseconds))
   {
      Print("GoldHunter: millisecond timer setup failed: ", GetLastError());
      return INIT_FAILED;
   }
   g_last_signal_id=LoadLastSignalId();
   g_last_message="GoldHunter predictor bridge active. Waiting for signal file: "+InpSignalFile;
   DrawPanel();
   CheckSignal();
   Print("GoldHunter predictor alert bridge started. Signal-only; no trade execution.");
   return INIT_SUCCEEDED;
}

void OnTimer()
{
   CheckSignal();
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   ObjectDelete(0,g_object_prefix+"PANEL");
}

void OnTick()
{
   // Timer-driven file polling is used so alerts work even on quiet ticks.
}
//+------------------------------------------------------------------+
