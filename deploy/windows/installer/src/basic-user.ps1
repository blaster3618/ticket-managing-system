# Setup and open.ps1 select the built-in Administrator. This drop-only helper also runs
# under an elevated Windows test account to verify the boundary without launching Setup.
# Only the original user's own token is used. No login, policy changes or elevated fallback.
param(
    [Parameter(Mandatory)][string]$Image,
    [Parameter(Mandatory)][string]$Parameters
)
$ErrorActionPreference = 'Stop'
$env:PSModulePath = "$PSHOME\Modules"
try {
    $principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -or
        $principal.Identity.User.Value -notmatch '^S-1-5-21-(?:\d+-){3}\d+\z') { exit 25 }
    $directory = [Environment]::CurrentDirectory
    if ($Image -ne "$PSHOME\powershell.exe") {
        # The only other child is the isolated maintenance verifier in the selected slot.
        $slot = [IO.Path]::GetDirectoryName($directory)
        $programs = [Environment]::GetFolderPath('ProgramFiles')
        if (!$programs -or [IO.Path]::GetDirectoryName($slot) -ne $programs -or
            [IO.Path]::GetFileName($slot) -notmatch '^Ticket Support System( - Imported)?( - Maintenance)?\z' -or
            $directory -ne "$slot\Application" -or $Image -ne "$slot\Runtime\Python\python.exe") { exit 25 }
    }
    # Keep the inner command line as data. Never evaluate it in the elevated shell.
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;

public static class PortalBasicUser {
    [StructLayout(LayoutKind.Sequential)]
    struct Startup {
        public int size;
        public IntPtr reserved, desktop, title;
        public int x, y, width, height, columns, rows, fill, flags;
        public short show, reservedSize;
        public IntPtr reservedBytes, stdin, stdout, stderr;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Child {
        public IntPtr process, thread;
        public int processId, threadId;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Label {
        public IntPtr sid;
        public int attributes;
    }
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool SaferCreateLevel(int scope, int level, int flags, out IntPtr handle, IntPtr reserved);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool SaferComputeTokenFromLevel(IntPtr level, IntPtr original, out IntPtr token, int flags, IntPtr reserved);
    [DllImport("advapi32.dll")]
    static extern bool SaferCloseLevel(IntPtr level);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool GetTokenInformation(IntPtr token, int kind, IntPtr data, int length, out int used);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool SetTokenInformation(IntPtr token, int kind, ref Label label, int length);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, ExactSpelling=true, SetLastError=true)]
    static extern bool CreateProcessAsUserW(IntPtr token, string image, StringBuilder command,
        IntPtr processAttributes, IntPtr threadAttributes, bool inherit, int flags, IntPtr environment,
        string directory, ref Startup startup, out Child child);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern uint WaitForSingleObject(IntPtr handle, uint timeout);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetExitCodeProcess(IntPtr process, out int result);
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr handle);

    static void Check(bool ok) {
        if (!ok) throw new Win32Exception(Marshal.GetLastWin32Error());
    }

    const int TokenIntegrityLevel = 25;
    static SecurityIdentifier Integrity(IntPtr token) {
        IntPtr buffer = Marshal.AllocHGlobal(128);
        try {
            int used;
            Check(GetTokenInformation(token, TokenIntegrityLevel, buffer, 128, out used));
            return new SecurityIdentifier(Marshal.ReadIntPtr(buffer));
        } finally { Marshal.FreeHGlobal(buffer); }
    }

    static void CheckUser(IntPtr token) {
        using (var original = WindowsIdentity.GetCurrent())
        using (var user = new WindowsIdentity(token)) {
            var principal = new WindowsPrincipal(user);
            if (user.User != original.User || principal.IsInRole(WindowsBuiltInRole.Administrator) ||
                principal.IsInRole(WindowsBuiltInRole.PowerUser))
                throw new InvalidOperationException("Basic User required.");
        }
        var medium = new SecurityIdentifier("S-1-16-8192");
        var current = Integrity(token);
        // Some hosts retain high integrity after the administrator groups are removed.
        if (current.Value == "S-1-16-12288") {
            var bytes = new byte[medium.BinaryLength];
            medium.GetBinaryForm(bytes, 0);
            var label = new Label { sid = Marshal.AllocHGlobal(bytes.Length), attributes = 0x20 };
            try {
                Marshal.Copy(bytes, 0, label.sid, bytes.Length);
                Check(SetTokenInformation(token, TokenIntegrityLevel, ref label, Marshal.SizeOf(label) + bytes.Length));
            } finally { Marshal.FreeHGlobal(label.sid); }
        }
        if (Integrity(token) != medium) throw new InvalidOperationException("Medium integrity required.");
    }

    public static int Run(string image, string args, string directory) {
        IntPtr level;
        Check(SaferCreateLevel(1, 0x20000, 1, out level, IntPtr.Zero)); // Machine, Normal User, open
        try {
            IntPtr token;
            // NULL_IF_EQUAL. Keep software restriction policies and AppLocker checks enabled.
            Check(SaferComputeTokenFromLevel(level, IntPtr.Zero, out token, 1, IntPtr.Zero));
            if (token == IntPtr.Zero) throw new InvalidOperationException("Token was not restricted.");
            try {
                CheckUser(token);
                var startup = new Startup { size = Marshal.SizeOf(typeof(Startup)) };
                var command = new StringBuilder("\"" + image + "\" " + args);
                Child child;
                Check(CreateProcessAsUserW(token, image, command, IntPtr.Zero, IntPtr.Zero, false,
                    0x08000000, IntPtr.Zero, directory, ref startup, out child)); // CREATE_NO_WINDOW
                try {
                    Check(WaitForSingleObject(child.process, UInt32.MaxValue) == 0);
                    int result;
                    Check(GetExitCodeProcess(child.process, out result));
                    return result;
                } finally {
                    CloseHandle(child.thread);
                    CloseHandle(child.process);
                }
            } finally { CloseHandle(token); }
        } finally { SaferCloseLevel(level); }
    }
}
'@
    exit ([PortalBasicUser]::Run($Image, $Parameters, $directory))
} catch {
    [Console]::Error.WriteLine('Could not run as Windows Basic User. ' + $_.Exception.GetBaseException().Message)
    exit 25
}
