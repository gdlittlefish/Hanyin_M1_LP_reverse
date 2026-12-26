# 枚举打印机 BLE GATT 服务（只读诊断）v2
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-Op($WinRtOp) {
    $t = $WinRtOp.GetType().GetGenericArguments()[0]
    $asTask = $asTaskGeneric.MakeGenericMethod($t)
    $netTask = $asTask.Invoke($null, @($WinRtOp))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$null = [Windows.Devices.Bluetooth.BluetoothLEDevice, Windows.Devices.Bluetooth, ContentType = WindowsRuntime]

Write-Output "Connecting to 06:13:6B:51:F1:5E over BLE..."
$ble = Await-Op ([Windows.Devices.Bluetooth.BluetoothLEDevice]::FromBluetoothAddressAsync([UInt64]"0x06136B51F15E"))

if ($null -eq $ble) {
    Write-Output "BLE: device not reachable as BluetoothLEDevice"
    exit 0
}
Write-Output ("BLE device: " + $ble.Name + "  connStatus=" + $ble.ConnectionStatus)

for ($attempt = 1; $attempt -le 2; $attempt++) {
    $svcResult = Await-Op ($ble.GetGattServicesAsync())
    Write-Output ("GATT attempt " + $attempt + ": status=" + $svcResult.Status + "  count=" + $svcResult.Services.Count)
    if ($svcResult.Services.Count -gt 0) {
        foreach ($svc in $svcResult.Services) {
            Write-Output ("SERVICE: " + $svc.Uuid)
            $chResult = Await-Op ($svc.GetCharacteristicsAsync())
            foreach ($ch in $chResult.Characteristics) {
                Write-Output ("   CHAR: " + $ch.Uuid + "  props=" + $ch.CharacteristicProperties)
            }
        }
        break
    }
    Start-Sleep -Seconds 2
}
