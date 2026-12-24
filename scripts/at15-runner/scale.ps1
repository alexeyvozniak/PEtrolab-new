if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Hosted runner only' }
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class ScreenQA {
 [DllImport("user32.dll")] static extern int GetDisplayConfigBufferSizes(uint flags,out uint paths,out uint modes);
 [DllImport("user32.dll")] static extern int QueryDisplayConfig(uint flags,ref uint paths, [Out] byte[] path,ref uint modes,[Out] byte[] mode,IntPtr topology);
 [DllImport("user32.dll")] static extern int DisplayConfigGetDeviceInfo([In,Out] int[] info);
 [DllImport("user32.dll")] static extern int DisplayConfigSetDeviceInfo([In] int[] info);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool EnumDisplaySettings(string name,int n,[In,Out] byte[] data);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int ChangeDisplaySettings(byte[] data,int flags);
 static void Check(int n){if(n!=0) throw new Exception("Display operation: "+n);}
 public static void Resolution(){
  var dm=new byte[220];dm[68]=220;
  for(int n=0;EnumDisplaySettings(null,n,dm);n++){
   if(BitConverter.ToInt32(dm,172)==1920 && BitConverter.ToInt32(dm,176)==1080 && BitConverter.ToInt32(dm,168)==32){
    BitConverter.GetBytes(0x180000).CopyTo(dm,72);
    Check(ChangeDisplaySettings(dm,2)); Check(ChangeDisplaySettings(dm,0)); return;
   }
  }
  Console.WriteLine("Using existing resolution");
 }
 public static int Scale(int step){
  uint n,m; Check(GetDisplayConfigBufferSizes(2,out n,out m));
  byte[] paths=new byte[72*n], modes=new byte[64*m];
  Check(QueryDisplayConfig(2,ref n,paths,ref m,modes,IntPtr.Zero));
  if(n!=1)throw new Exception("Expected one virtual display");
  int[] info={-3,32,0,0,0,0,0,0};Buffer.BlockCopy(paths,0,info,8,12);
  Check(DisplayConfigGetDeviceInfo(info));
  int index=info[6]-info[5];
  Console.WriteLine("Scale indices current {0}, max {1}",index,info[7]-info[5]);
  if(step>=0 && step!=index){
   if(step>info[7]-info[5])throw new Exception("Scale unavailable");
   int[] set={-4,24,info[2],info[3],info[4],info[5]+step};
   Check(DisplayConfigSetDeviceInfo(set));
  }
  return index;
 }
}
'@
[ScreenQA]::Resolution()
Start-Sleep -Seconds 3
$initial=[ScreenQA]::Scale(-1)
try {
 foreach ($step in 0,1,2) {
  [void][ScreenQA]::Scale($step)
  Start-Sleep -Seconds 4
  if ([ScreenQA]::Scale(-1) -ne $step) {throw 'Scale was not applied'}
  node scripts/at15-runner/window.mjs
  if($LASTEXITCODE){throw 'Window checks failed'}
  $percent=100+25*$step
  $e=Get-Content "$env:PETROLAB_QA_MEDIA_SEED/system-$percent.json" -Raw | ConvertFrom-Json
  if($e.system.dpi -ne (96+24*$step)){throw 'DPI mismatch'}
 }
} finally { [void][ScreenQA]::Scale($initial) }
