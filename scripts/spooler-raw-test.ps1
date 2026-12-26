param(
    [string]$Printer = "ZDesigner ZD421-203dpi ZPL",
    [string]$File = "E:\project\hanyinm1\analysis\test.zpl"
)
$src = @"
using System;
using System.Runtime.InteropServices;
public class RawPrinter {
  [DllImport("winspool.Drv", SetLastError=true, CharSet=CharSet.Unicode)]
  static extern bool OpenPrinter(string src, out IntPtr h, IntPtr doc);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool StartDocPrinter(IntPtr h, int level, [In, MarshalAs(UnmanagedType.LPStruct)] DOCINFOA di);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool StartPagePrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool WritePrinter(IntPtr h, IntPtr p, int cb, out int written);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool EndPagePrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool EndDocPrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)]
  static extern bool ClosePrinter(IntPtr h);
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Ansi)]
  public class DOCINFOA { [MarshalAs(UnmanagedType.LPStr)] public string docName;
    [MarshalAs(UnmanagedType.LPStr)] public string outputFile;
    [MarshalAs(UnmanagedType.LPStr)] public string dataType; }
  public static bool Send(string printer, string docName, byte[] data) {
    IntPtr h;
    if (!OpenPrinter(printer, out h, IntPtr.Zero)) return false;
    var di = new DOCINFOA { docName = docName, outputFile = null, dataType = "RAW" };
    bool ok = StartDocPrinter(h, 1, di);
    ok = ok && StartPagePrinter(h);
    IntPtr p = Marshal.AllocHGlobal(data.Length);
    Marshal.Copy(data, 0, p, data.Length);
    int written = 0;
    ok = ok && WritePrinter(h, p, data.Length, out written);
    Marshal.FreeHGlobal(p);
    EndPagePrinter(h);
    EndDocPrinter(h);
    ClosePrinter(h);
    return ok;
  }
}
"@
Add-Type -TypeDefinition $src
$bytes = [IO.File]::ReadAllBytes($File)
$ok = [RawPrinter]::Send($Printer, "HPRT RAW test", $bytes)
Write-Output ("spooler RAW -> '" + $Printer + "': " + $ok + " (" + $bytes.Length + " bytes)")

