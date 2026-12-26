param(
    [string]$PortName = "COM4",
    [int]$Baud = 9600,
    [string]$Lang = "tspl"
)

$sp = New-Object System.IO.Ports.SerialPort($PortName)
$sp.BaudRate = $Baud
$sp.DataBits = 8
$sp.Parity = [System.IO.Ports.Parity]::None
$sp.StopBits = [System.IO.Ports.StopBits]::One
$sp.ReadTimeout = 2000
$sp.WriteTimeout = 5000
$sp.DtrEnable = $true
$sp.RtsEnable = $true

$nl = "`r`n"
switch ($Lang.ToLower()) {
    "tspl" {
        $cmd = "SIZE 30 mm,20 mm${nl}GAP 2 mm,0${nl}DIRECTION 1${nl}CLS${nl}" +
               "TEXT 20,20,`"3`",0,1,1,`"M1 TSPL OK`"${nl}" +
               "BARCODE 20,60,`"128`",50,1,0,2,2,`"12345678`"${nl}" +
               "PRINT 1${nl}"
    }
    "cpcl" {
        $cmd = "! 0 200 200 200 1${nl}" +
               "PAGE-WIDTH 400${nl}" +
               "T 4 0 20 20 M1 CPCL OK${nl}" +
               "B 128 1 1 20 60 30 12345678${nl}" +
               "FORM${nl}PRINT${nl}"
    }
    "escpos" {
        $text = "M1 ESCPOS OK`n`n`n"
        $bytes = [System.Text.Encoding]::ASCII.GetBytes($text)
        $init = [byte[]](0x1B, 0x40)
        $feed = [byte[]](0x0A, 0x0A, 0x0A)
        $all = $init + $bytes + $feed
        $sp.Open()
        $sp.Write($all, 0, $all.Length)
        Start-Sleep -Seconds 3
        if ($sp.BytesToRead -gt 0) {
            $r = $sp.ReadExisting()
            Write-Output ("RESPONSE: " + (($r.ToCharArray() | ForEach-Object { "{0:X2}" -f [int]$_ }) -join " "))
        } else { Write-Output "NO RESPONSE" }
        $sp.Close()
        exit 0
    }
}

try {
    $sp.Open()
    Start-Sleep -Milliseconds 500
    if ($sp.BytesToRead -gt 0) { Write-Output ("PENDING: " + $sp.ReadExisting()) }
    Write-Output "SENDING..."
    Write-Output $cmd
    $sp.Write($cmd)
    Start-Sleep -Seconds 4
    if ($sp.BytesToRead -gt 0) {
        $r = $sp.ReadExisting()
        Write-Output ("RESPONSE: " + (($r.ToCharArray() | ForEach-Object { "{0:X2}" -f [int]$_ }) -join " "))
    } else { Write-Output "NO RESPONSE" }
    $sp.Close()
} catch {
    Write-Output ("ERROR: " + $_.Exception.Message)
}
