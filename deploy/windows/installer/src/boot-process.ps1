# A signed-in user may only have limited query rights on the same account's session-0 processes.
function Get-PortalImagePath([int]$ProcessId) {
    if (!('PortalProcessImage' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class PortalProcessImage {
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern SafeProcessHandle OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool QueryFullProcessImageName(SafeProcessHandle process, uint flags, StringBuilder path, ref int size);

    public static string Read(int pid) {
        using (var process = OpenProcess(0x1000, false, pid)) { // PROCESS_QUERY_LIMITED_INFORMATION
            var path = new StringBuilder(32768);
            int size = path.Capacity;
            if (process.IsInvalid || !QueryFullProcessImageName(process, 0, path, ref size))
                throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            return path.ToString();
        }
    }
}
'@
    }
    [PortalProcessImage]::Read($ProcessId)
}
