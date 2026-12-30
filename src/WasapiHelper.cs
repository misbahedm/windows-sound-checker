using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace SoundChecker
{
    internal enum EDataFlow : int
    {
        eRender = 0,
        eCapture = 1,
        eAll = 2
    }

    internal enum ERole : int
    {
        eConsole = 0,
        eMultimedia = 1,
        eCommunications = 2
    }

    internal enum AUDCLNT_SHAREMODE : int
    {
        AUDCLNT_SHAREMODE_SHARED = 0,
        AUDCLNT_SHAREMODE_EXCLUSIVE = 1
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct PROPERTYKEY
    {
        public Guid fmtid;
        public uint pid;
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct PROPVARIANT
    {
        public ushort vt;
        public ushort wReserved1;
        public ushort wReserved2;
        public ushort wReserved3;
        public IntPtr p;
        public IntPtr p2;
    }

    [ComImport]
    [Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    internal class MMDeviceEnumeratorComObject
    {
    }

    [ComImport]
    [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDeviceEnumerator
    {
        [PreserveSig]
        int EnumAudioEndpoints(EDataFlow dataFlow, uint dwStateMask, out IMMDeviceCollection ppDevices);

        [PreserveSig]
        int GetDefaultAudioEndpoint(EDataFlow dataFlow, ERole role, out IMMDevice ppEndpoint);

        [PreserveSig]
        int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string pwstrId, out IMMDevice ppDevice);

        [PreserveSig]
        int RegisterEndpointNotificationCallback(IntPtr pClient);

        [PreserveSig]
        int UnregisterEndpointNotificationCallback(IntPtr pClient);
    }

    [ComImport]
    [Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDeviceCollection
    {
        [PreserveSig]
        int GetCount(out uint pcDevices);

        [PreserveSig]
        int Item(uint nDevice, out IMMDevice ppDevice);
    }

    [ComImport]
    [Guid("D666063F-1587-4E43-81F1-B948E807363F")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDevice
    {
        [PreserveSig]
        int Activate(ref Guid iid, uint dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);

        [PreserveSig]
        int OpenPropertyStore(uint stgmAccess, out IPropertyStore ppProperties);

        [PreserveSig]
        int GetId([MarshalAs(UnmanagedType.LPWStr)] out string ppstrId);

        [PreserveSig]
        int GetState(out uint pdwState);
    }

    [ComImport]
    [Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IPropertyStore
    {
        [PreserveSig]
        int GetCount(out uint cProps);

        [PreserveSig]
        int GetAt(uint iProp, out PROPERTYKEY pkey);

        [PreserveSig]
        int GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);

        [PreserveSig]
        int SetValue(ref PROPERTYKEY key, ref PROPVARIANT propvar);

        [PreserveSig]
        int Commit();
    }

    [ComImport]
    [Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioClient
    {
        [PreserveSig]
        int Initialize(
            AUDCLNT_SHAREMODE ShareMode,
            uint StreamFlags,
            long hnsBufferDuration,
            long hnsPeriodicity,
            IntPtr pFormat,
            IntPtr AudioSessionGuid);

        [PreserveSig]
        int GetBufferSize(out uint pNumBufferFrames);

        [PreserveSig]
        int GetStreamLatency(out long phnsLatency);

        [PreserveSig]
        int GetCurrentPadding(out uint pNumPaddingFrames);

        [PreserveSig]
        int IsFormatSupported(AUDCLNT_SHAREMODE ShareMode, IntPtr pFormat, out IntPtr ppClosestMatch);

        [PreserveSig]
        int GetMixFormat(out IntPtr ppDeviceFormat);

        [PreserveSig]
        int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);

        [PreserveSig]
        int Start();

        [PreserveSig]
        int Stop();

        [PreserveSig]
        int Reset();

        [PreserveSig]
        int SetEventHandle(IntPtr eventHandle);

        [PreserveSig]
        int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
    }

    [ComImport]
    [Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioCaptureClient
    {
        [PreserveSig]
        int GetBuffer(
            out IntPtr ppData,
            out uint pNumFramesToRead,
            out uint pdwFlags,
            out ulong pu64DevicePosition,
            out ulong pu64QPCPosition);

        [PreserveSig]
        int ReleaseBuffer(uint NumFramesRead);

        [PreserveSig]
        int GetNextPacketSize(out uint pNumFramesInNextPacket);
    }

    [ComImport]
    [Guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")]
    [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioRenderClient
    {
        [PreserveSig]
        int GetBuffer(uint NumFramesRequested, out IntPtr ppData);

        [PreserveSig]
        int ReleaseBuffer(uint NumFramesWritten, uint dwFlags);
    }

    internal class MixFormatInfo
    {
        public ushort FormatTag;
        public ushort Channels;
        public uint SampleRate;
        public uint AvgBytesPerSec;
        public ushort BlockAlign;
        public ushort BitsPerSample;
        public ushort CbSize;
        public bool IsFloat;
        public string FormatLabel;
    }

    internal class TelemetryEvent
    {
        public double TimeSec;
        public string Type;
        public double ValueMs;
        public string Detail;
    }

    internal static class Program
    {
        private const uint DEVICE_STATE_ACTIVE = 0x00000001;
        private const uint STGM_READ = 0x00000000;
        private const uint CLSCTX_ALL = 0x17;
        private const uint AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
        private const uint AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY = 0x1;
        private const uint AUDCLNT_BUFFERFLAGS_SILENT = 0x2;
        private const uint AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR = 0x4;

        private static readonly Guid IID_IAudioClient = new Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
        private static readonly Guid IID_IAudioCaptureClient = new Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");
        private static readonly Guid IID_IAudioRenderClient = new Guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2");
        private static readonly Guid KSDATAFORMAT_SUBTYPE_IEEE_FLOAT = new Guid("00000003-0000-0010-8000-00aa00389b71");
        private static readonly Guid KSDATAFORMAT_SUBTYPE_PCM = new Guid("00000001-0000-0010-8000-00aa00389b71");

        private static PROPERTYKEY PKEY_Device_FriendlyName = new PROPERTYKEY
        {
            fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"),
            pid = 14
        };

        private static PROPERTYKEY PKEY_DeviceInterface_FriendlyName = new PROPERTYKEY
        {
            fmtid = new Guid("026e516e-b814-414b-83cd-856d6fef4822"),
            pid = 2
        };

        [DllImport("ole32.dll")]
        private static extern void CoTaskMemFree(IntPtr pv);

        [DllImport("ole32.dll")]
        private static extern int PropVariantClear(ref PROPVARIANT pvar);

        [DllImport("winmm.dll")]
        private static extern uint timeBeginPeriod(uint uPeriod);

        [DllImport("winmm.dll")]
        private static extern uint timeEndPeriod(uint uPeriod);

        [STAThread]
        private static int Main(string[] args)
        {
            Console.OutputEncoding = Encoding.UTF8;
            if (args.Length == 0)
            {
                Console.Error.WriteLine("Usage: WasapiHelper.exe <list|record> [options]");
                return 1;
            }

            try
            {
                string cmd = args[0].ToLowerInvariant();
                if (cmd == "list")
                {
                    return CmdListDevices();
                }
                if (cmd == "record")
                {
                    return CmdRecord(args);
                }

                Console.Error.WriteLine("Unknown command: " + cmd);
                return 1;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("{\"error\": " + JsonString(ex.Message) + ", \"stack\": " + JsonString(ex.ToString()) + "}");
                return 2;
            }
        }

        private static int CmdListDevices()
        {
            var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumeratorComObject();
            string defaultRenderId = GetDefaultDeviceId(enumerator, EDataFlow.eRender);
            string defaultCaptureId = GetDefaultDeviceId(enumerator, EDataFlow.eCapture);

            var sb = new StringBuilder();
            sb.Append("{");
            sb.Append("\"defaultRenderId\":").Append(JsonString(defaultRenderId)).Append(",");
            sb.Append("\"defaultCaptureId\":").Append(JsonString(defaultCaptureId)).Append(",");
            sb.Append("\"renderDevices\":[");
            AppendDeviceList(sb, enumerator, EDataFlow.eRender, defaultRenderId);
            sb.Append("],\"captureDevices\":[");
            AppendDeviceList(sb, enumerator, EDataFlow.eCapture, defaultCaptureId);
            sb.Append("]}");

            Console.WriteLine(sb.ToString());
            return 0;
        }

        private static string GetDefaultDeviceId(IMMDeviceEnumerator enumerator, EDataFlow flow)
        {
            IMMDevice dev;
            int hr = enumerator.GetDefaultAudioEndpoint(flow, ERole.eMultimedia, out dev);
            if (hr != 0 || dev == null)
            {
                hr = enumerator.GetDefaultAudioEndpoint(flow, ERole.eConsole, out dev);
            }
            if (hr != 0 || dev == null) return "";
            string id;
            dev.GetId(out id);
            Marshal.ReleaseComObject(dev);
            return id ?? "";
        }

        private static void AppendDeviceList(StringBuilder sb, IMMDeviceEnumerator enumerator, EDataFlow flow, string defaultId)
        {
            IMMDeviceCollection coll;
            int hr = enumerator.EnumAudioEndpoints(flow, DEVICE_STATE_ACTIVE, out coll);
            if (hr != 0 || coll == null) return;

            uint count;
            coll.GetCount(out count);
            bool first = true;
            for (uint i = 0; i < count; i++)
            {
                IMMDevice dev;
                if (coll.Item(i, out dev) != 0 || dev == null) continue;
                try
                {
                    string id;
                    dev.GetId(out id);
                    string name = GetDeviceProperty(dev, PKEY_Device_FriendlyName);
                    string adapter = GetDeviceProperty(dev, PKEY_DeviceInterface_FriendlyName);
                    long defaultPeriodHns;
                    long minPeriodHns;
                    MixFormatInfo fmt = TryGetDeviceFormat(dev, out defaultPeriodHns, out minPeriodHns);

                    if (!first) sb.Append(",");
                    first = false;
                    sb.Append("{");
                    sb.Append("\"id\":").Append(JsonString(id ?? "")).Append(",");
                    sb.Append("\"name\":").Append(JsonString(name)).Append(",");
                    sb.Append("\"adapter\":").Append(JsonString(adapter)).Append(",");
                    sb.Append("\"isDefault\":").Append(id == defaultId ? "true" : "false").Append(",");
                    sb.Append("\"flow\":").Append(JsonString(flow == EDataFlow.eRender ? "render" : "capture")).Append(",");
                    if (fmt != null)
                    {
                        sb.Append("\"sampleRate\":").Append(fmt.SampleRate).Append(",");
                        sb.Append("\"channels\":").Append(fmt.Channels).Append(",");
                        sb.Append("\"bitsPerSample\":").Append(fmt.BitsPerSample).Append(",");
                        sb.Append("\"format\":").Append(JsonString(fmt.FormatLabel)).Append(",");
                        sb.Append("\"defaultPeriodMs\":").Append(FormatDouble(defaultPeriodHns / 10000.0)).Append(",");
                        sb.Append("\"minPeriodMs\":").Append(FormatDouble(minPeriodHns / 10000.0));
                    }
                    else
                    {
                        sb.Append("\"sampleRate\":0,\"channels\":0,\"bitsPerSample\":0,\"format\":\"unknown\",\"defaultPeriodMs\":0,\"minPeriodMs\":0");
                    }
                    sb.Append("}");
                }
                finally
                {
                    Marshal.ReleaseComObject(dev);
                }
            }
            Marshal.ReleaseComObject(coll);
        }

        private static string GetDeviceProperty(IMMDevice dev, PROPERTYKEY key)
        {
            IPropertyStore store;
            if (dev.OpenPropertyStore(STGM_READ, out store) != 0 || store == null) return "";
            try
            {
                PROPVARIANT pv;
                if (store.GetValue(ref key, out pv) == 0)
                {
                    try
                    {
                        if (pv.vt == 31 && pv.p != IntPtr.Zero)
                        {
                            return Marshal.PtrToStringUni(pv.p) ?? "";
                        }
                    }
                    finally
                    {
                        PropVariantClear(ref pv);
                    }
                }
            }
            finally
            {
                Marshal.ReleaseComObject(store);
            }
            return "";
        }

        private static MixFormatInfo TryGetDeviceFormat(IMMDevice dev, out long defaultPeriodHns, out long minPeriodHns)
        {
            defaultPeriodHns = 0;
            minPeriodHns = 0;
            object obj;
            Guid iid = IID_IAudioClient;
            if (dev.Activate(ref iid, CLSCTX_ALL, IntPtr.Zero, out obj) != 0 || obj == null) return null;
            var client = (IAudioClient)obj;
            IntPtr pFmt = IntPtr.Zero;
            try
            {
                client.GetDevicePeriod(out defaultPeriodHns, out minPeriodHns);
                if (client.GetMixFormat(out pFmt) == 0 && pFmt != IntPtr.Zero)
                {
                    return ParseMixFormat(pFmt);
                }
            }
            finally
            {
                if (pFmt != IntPtr.Zero) CoTaskMemFree(pFmt);
                Marshal.ReleaseComObject(client);
            }
            return null;
        }

        private static MixFormatInfo ParseMixFormat(IntPtr pFmt)
        {
            var info = new MixFormatInfo();
            info.FormatTag = (ushort)Marshal.ReadInt16(pFmt, 0);
            info.Channels = (ushort)Marshal.ReadInt16(pFmt, 2);
            info.SampleRate = (uint)Marshal.ReadInt32(pFmt, 4);
            info.AvgBytesPerSec = (uint)Marshal.ReadInt32(pFmt, 8);
            info.BlockAlign = (ushort)Marshal.ReadInt16(pFmt, 12);
            info.BitsPerSample = (ushort)Marshal.ReadInt16(pFmt, 14);
            info.CbSize = (ushort)Marshal.ReadInt16(pFmt, 16);

            if (info.FormatTag == 3)
            {
                info.IsFloat = true;
                info.FormatLabel = "IEEE Float " + info.BitsPerSample + "-bit";
            }
            else if (info.FormatTag == 1)
            {
                info.IsFloat = false;
                info.FormatLabel = "PCM " + info.BitsPerSample + "-bit";
            }
            else if (info.FormatTag == 0xFFFE && info.CbSize >= 22)
            {
                byte[] guidBytes = new byte[16];
                Marshal.Copy(IntPtr.Add(pFmt, 24), guidBytes, 0, 16);
                var subFormat = new Guid(guidBytes);
                if (subFormat == KSDATAFORMAT_SUBTYPE_IEEE_FLOAT)
                {
                    info.IsFloat = true;
                    info.FormatLabel = "IEEE Float " + info.BitsPerSample + "-bit (Extensible)";
                }
                else if (subFormat == KSDATAFORMAT_SUBTYPE_PCM)
                {
                    info.IsFloat = false;
                    info.FormatLabel = "PCM " + info.BitsPerSample + "-bit (Extensible)";
                }
                else
                {
                    info.IsFloat = false;
                    info.FormatLabel = "Extensible (" + subFormat + ")";
                }
            }
            else
            {
                info.FormatLabel = "Tag " + info.FormatTag;
            }
            return info;
        }

        private static int CmdRecord(string[] args)
        {
            string mode = "loopback"; // loopback or mic
            string deviceId = "";
            string outWav = "";
            string outTelemetry = "";
            string stopFile = "";
            double durationSec = 10.0;
            double toneHz = 0.0;
            string testPattern = "none";

            for (int i = 1; i < args.Length; i++)
            {
                string a = args[i];
                if (a == "--mode" && i + 1 < args.Length) mode = args[++i].ToLowerInvariant();
                else if (a == "--device" && i + 1 < args.Length) deviceId = args[++i];
                else if (a == "--wav" && i + 1 < args.Length) outWav = args[++i];
                else if (a == "--telemetry" && i + 1 < args.Length) outTelemetry = args[++i];
                else if (a == "--duration" && i + 1 < args.Length) durationSec = double.Parse(args[++i], CultureInfo.InvariantCulture);
                else if (a == "--tone-hz" && i + 1 < args.Length) toneHz = double.Parse(args[++i], CultureInfo.InvariantCulture);
                else if (a == "--test-pattern" && i + 1 < args.Length) testPattern = args[++i].ToLowerInvariant();
                else if (a == "--stop-file" && i + 1 < args.Length) stopFile = args[++i];
            }
            if (testPattern == "none" && toneHz > 0.0) testPattern = "tone";
            if (testPattern == "tone" && toneHz <= 0.0) toneHz = 440.0;

            if (string.IsNullOrEmpty(outWav))
            {
                Console.Error.WriteLine("Missing --wav argument");
                return 1;
            }

            bool isLoopback = (mode == "loopback");
            var enumerator = (IMMDeviceEnumerator)new MMDeviceEnumeratorComObject();
            IMMDevice device = null;
            int hr;

            if (!string.IsNullOrEmpty(deviceId))
            {
                hr = enumerator.GetDevice(deviceId, out device);
            }
            else
            {
                hr = enumerator.GetDefaultAudioEndpoint(isLoopback ? EDataFlow.eRender : EDataFlow.eCapture, ERole.eMultimedia, out device);
                if (hr != 0 || device == null)
                {
                    hr = enumerator.GetDefaultAudioEndpoint(isLoopback ? EDataFlow.eRender : EDataFlow.eCapture, ERole.eConsole, out device);
                }
            }

            if (hr != 0 || device == null)
            {
                Console.Error.WriteLine("{\"error\":\"Could not open audio device (HRESULT 0x" + hr.ToString("X8") + ")\"}");
                return 3;
            }

            string resolvedId;
            device.GetId(out resolvedId);
            string deviceName = GetDeviceProperty(device, PKEY_Device_FriendlyName);
            string adapterName = GetDeviceProperty(device, PKEY_DeviceInterface_FriendlyName);

            object capClientObj;
            Guid iidClient = IID_IAudioClient;
            hr = device.Activate(ref iidClient, CLSCTX_ALL, IntPtr.Zero, out capClientObj);
            if (hr != 0) throw new COMException("Activate capture IAudioClient failed", hr);
            var captureAudioClient = (IAudioClient)capClientObj;

            IntPtr pMixFmt = IntPtr.Zero;
            IAudioClient anchorRenderClient = null;
            IAudioRenderClient renderService = null;
            IntPtr pRenderFmt = IntPtr.Zero;
            Thread renderThread = null;
            Thread jitterThread = null;
            var stopRender = new ManualResetEventSlim(false);
            var stopJitter = new ManualResetEventSlim(false);

            var jitterSpikes = new List<TelemetryEvent>();
            double maxTimerJitterMs = 0.0;
            double avgTimerJitterMs = 0.0;
            long timerSamples = 0;

            timeBeginPeriod(1);
            try
            {
                hr = captureAudioClient.GetMixFormat(out pMixFmt);
                if (hr != 0 || pMixFmt == IntPtr.Zero) throw new COMException("GetMixFormat failed", hr);
                MixFormatInfo fmt = ParseMixFormat(pMixFmt);

                long defaultPeriodHns, minPeriodHns;
                captureAudioClient.GetDevicePeriod(out defaultPeriodHns, out minPeriodHns);

                long bufferDuration = 10000000; // 1.0 second buffer
                uint flags = isLoopback ? AUDCLNT_STREAMFLAGS_LOOPBACK : 0;
                hr = captureAudioClient.Initialize(AUDCLNT_SHAREMODE.AUDCLNT_SHAREMODE_SHARED, flags, bufferDuration, 0, pMixFmt, IntPtr.Zero);
                if (hr != 0) throw new COMException("Capture IAudioClient.Initialize failed", hr);

                uint capBufFrames;
                captureAudioClient.GetBufferSize(out capBufFrames);

                object capSvcObj;
                Guid iidCap = IID_IAudioCaptureClient;
                hr = captureAudioClient.GetService(ref iidCap, out capSvcObj);
                if (hr != 0) throw new COMException("GetService IAudioCaptureClient failed", hr);
                var captureService = (IAudioCaptureClient)capSvcObj;

                // In loopback mode, start a render anchor stream on the same device:
                // - Feeds silence when toneHz <= 0 so Windows keeps pumping audio clock continuously during gaps/stutters!
                // - Feeds a clean sine wave when toneHz > 0 for the Built-in Clean Tone Diagnostic Test!
                uint renderBufFrames = 0;
                MixFormatInfo renderFmt = null;
                if (isLoopback)
                {
                    object renClientObj;
                    hr = device.Activate(ref iidClient, CLSCTX_ALL, IntPtr.Zero, out renClientObj);
                    if (hr == 0 && renClientObj != null)
                    {
                        anchorRenderClient = (IAudioClient)renClientObj;
                        hr = anchorRenderClient.GetMixFormat(out pRenderFmt);
                        if (hr == 0 && pRenderFmt != IntPtr.Zero)
                        {
                            renderFmt = ParseMixFormat(pRenderFmt);
                            hr = anchorRenderClient.Initialize(AUDCLNT_SHAREMODE.AUDCLNT_SHAREMODE_SHARED, 0, 2000000, 0, pRenderFmt, IntPtr.Zero);
                            if (hr == 0)
                            {
                                anchorRenderClient.GetBufferSize(out renderBufFrames);
                                object renSvcObj;
                                Guid iidRen = IID_IAudioRenderClient;
                                if (anchorRenderClient.GetService(ref iidRen, out renSvcObj) == 0 && renSvcObj != null)
                                {
                                    renderService = (IAudioRenderClient)renSvcObj;
                                }
                            }
                        }
                    }
                }

                int outChannels = fmt.Channels >= 2 ? 2 : 1;
                int outSampleRate = (int)fmt.SampleRate;
                int outBitsPerSample = 16;

                var sw = Stopwatch.StartNew();

                // Background high-resolution timer / scheduling jitter monitor (proxy for DPC/CPU stalls)
                jitterThread = new Thread(() =>
                {
                    double sumErr = 0.0;
                    long count = 0;
                    var jsw = Stopwatch.StartNew();
                    double prevMs = jsw.Elapsed.TotalMilliseconds;
                    while (!stopJitter.IsSet)
                    {
                        Thread.Sleep(5);
                        double nowMs = jsw.Elapsed.TotalMilliseconds;
                        double delta = nowMs - prevMs;
                        prevMs = nowMs;
                        double overshoot = Math.Max(0.0, delta - 5.0);
                        sumErr += overshoot;
                        count++;
                        if (overshoot > maxTimerJitterMs) maxTimerJitterMs = overshoot;
                        if (overshoot >= 10.0)
                        {
                            lock (jitterSpikes)
                            {
                                if (jitterSpikes.Count < 300)
                                {
                                    jitterSpikes.Add(new TelemetryEvent
                                    {
                                        TimeSec = sw.Elapsed.TotalSeconds,
                                        Type = "timer_stall",
                                        ValueMs = overshoot,
                                        Detail = "OS thread scheduling stall (" + overshoot.ToString("F1", CultureInfo.InvariantCulture) + " ms overshoot)"
                                    });
                                }
                            }
                        }
                    }
                    timerSamples = count;
                    avgTimerJitterMs = count > 0 ? (sumErr / count) : 0.0;
                });
                jitterThread.IsBackground = true;
                jitterThread.Priority = ThreadPriority.AboveNormal;

                // Start render anchor thread if available
                if (anchorRenderClient != null && renderService != null && renderFmt != null)
                {
                    double localToneHz = toneHz;
                    string localPattern = testPattern;
                    double totalDur = durationSec;
                    renderThread = new Thread(() =>
                    {
                        long sampleIndex = 0;
                        double phase = 0.0;
                        double sr = renderFmt.SampleRate;
                        int ch = renderFmt.Channels;
                        bool isFlt = renderFmt.IsFloat;
                        int bps = renderFmt.BitsPerSample;
                        int fadeSamples = (int)(sr * 0.03); // 30ms fade-in/out
                        long totalToneSamples = (long)(sr * Math.Max(0.5, totalDur - 0.1));

                        // Pre-fill initial silent buffer
                        IntPtr initPtr;
                        if (renderService.GetBuffer(renderBufFrames, out initPtr) == 0)
                        {
                            renderService.ReleaseBuffer(renderBufFrames, AUDCLNT_BUFFERFLAGS_SILENT);
                        }
                        anchorRenderClient.Start();

                        while (!stopRender.IsSet)
                        {
                            uint padding;
                            if (anchorRenderClient.GetCurrentPadding(out padding) != 0) break;
                            uint avail = renderBufFrames > padding ? (renderBufFrames - padding) : 0;
                            if (avail > 0)
                            {
                                IntPtr pData;
                                if (renderService.GetBuffer(avail, out pData) == 0 && pData != IntPtr.Zero)
                                {
                                    if (localPattern == "none" && localToneHz <= 0.0)
                                    {
                                        renderService.ReleaseBuffer(avail, AUDCLNT_BUFFERFLAGS_SILENT);
                                    }
                                    else
                                    {
                                        FillToneBuffer(pData, avail, ch, isFlt, bps, sr, localToneHz, localPattern, ref sampleIndex, ref phase, fadeSamples, totalToneSamples);
                                        renderService.ReleaseBuffer(avail, 0);
                                    }
                                }
                            }
                            Thread.Sleep(5);
                        }
                        try { anchorRenderClient.Stop(); } catch { }
                    });
                    renderThread.IsBackground = true;
                    renderThread.Priority = ThreadPriority.Highest;
                    renderThread.Start();
                }

                // Start capture & timer jitter thread
                hr = captureAudioClient.Start();
                if (hr != 0) throw new COMException("captureAudioClient.Start failed", hr);
                sw.Restart();
                jitterThread.Start();

                int discontinuityCount = 0;
                int timestampErrorCount = 0;
                int silentPacketCount = 0;
                int totalPackets = 0;
                long totalFramesCaptured = 0;
                double maxPacketGapMs = 0.0;
                double maxRawPeak = 0.0;
                long clippedSamples = 0;
                ulong lastDevicePos = 0;
                bool hasLastDevicePos = false;
                double lastPacketTimeMs = -1.0;

                var wasapiEvents = new List<TelemetryEvent>();
                byte[] scratchBytes = new byte[65536];
                byte[] outPcmBytes = new byte[65536];

                Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outWav)));
                using (var fs = new FileStream(outWav, FileMode.Create, FileAccess.Write, FileShare.None))
                using (var bw = new BinaryWriter(fs))
                {
                    // Placeholder 44-byte WAV header
                    bw.Write(new byte[44]);

                    while (sw.Elapsed.TotalSeconds < durationSec)
                    {
                        if (!string.IsNullOrEmpty(stopFile) && File.Exists(stopFile))
                        {
                            break;
                        }

                        uint packetLength;
                        hr = captureService.GetNextPacketSize(out packetLength);
                        if (hr != 0) break;

                        if (packetLength == 0)
                        {
                            Thread.Sleep(3);
                            continue;
                        }

                        while (packetLength > 0)
                        {
                            IntPtr pData;
                            uint numFrames;
                            uint pktFlags;
                            ulong devPos;
                            ulong qpcPos;

                            hr = captureService.GetBuffer(out pData, out numFrames, out pktFlags, out devPos, out qpcPos);
                            if (hr != 0) break;

                            double nowSec = sw.Elapsed.TotalSeconds;
                            double nowMs = nowSec * 1000.0;
                            totalPackets++;

                            if (lastPacketTimeMs >= 0.0)
                            {
                                double gapMs = nowMs - lastPacketTimeMs;
                                if (gapMs > maxPacketGapMs) maxPacketGapMs = gapMs;
                                if (gapMs >= 40.0 && wasapiEvents.Count < 300)
                                {
                                    wasapiEvents.Add(new TelemetryEvent
                                    {
                                        TimeSec = nowSec,
                                        Type = "packet_gap",
                                        ValueMs = gapMs,
                                        Detail = "Delayed WASAPI audio packet (" + gapMs.ToString("F1", CultureInfo.InvariantCulture) + " ms between packets)"
                                    });
                                }
                            }
                            lastPacketTimeMs = nowMs;

                            if ((pktFlags & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY) != 0 && totalPackets > 1)
                            {
                                discontinuityCount++;
                                if (wasapiEvents.Count < 300)
                                {
                                    wasapiEvents.Add(new TelemetryEvent
                                    {
                                        TimeSec = nowSec,
                                        Type = "wasapi_discontinuity",
                                        ValueMs = (numFrames * 1000.0) / fmt.SampleRate,
                                        Detail = "WASAPI DATA_DISCONTINUITY flag reported by Windows Audio Engine"
                                    });
                                }
                            }

                            if ((pktFlags & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR) != 0)
                            {
                                timestampErrorCount++;
                                if (wasapiEvents.Count < 300)
                                {
                                    wasapiEvents.Add(new TelemetryEvent
                                    {
                                        TimeSec = nowSec,
                                        Type = "timestamp_error",
                                        ValueMs = 0,
                                        Detail = "WASAPI TIMESTAMP_ERROR flag reported by audio endpoint"
                                    });
                                }
                            }

                            if (hasLastDevicePos && devPos > lastDevicePos)
                            {
                                ulong expectedDelta = devPos - lastDevicePos;
                                if (expectedDelta > numFrames * 2 && expectedDelta > (ulong)(fmt.SampleRate * 0.02))
                                {
                                    double skippedMs = ((double)(expectedDelta - numFrames) * 1000.0) / fmt.SampleRate;
                                    if (wasapiEvents.Count < 300)
                                    {
                                        wasapiEvents.Add(new TelemetryEvent
                                        {
                                            TimeSec = nowSec,
                                            Type = "device_pos_jump",
                                            ValueMs = skippedMs,
                                            Detail = "Hardware device position jumped by " + skippedMs.ToString("F1", CultureInfo.InvariantCulture) + " ms"
                                        });
                                    }
                                }
                            }
                            if (numFrames > 0)
                            {
                                lastDevicePos = devPos;
                                hasLastDevicePos = true;
                            }

                            int outByteCount = (int)numFrames * outChannels * 2;
                            if (outPcmBytes.Length < outByteCount) outPcmBytes = new byte[outByteCount * 2];

                            bool isSilent = (pktFlags & AUDCLNT_BUFFERFLAGS_SILENT) != 0;
                            if (isSilent)
                            {
                                silentPacketCount++;
                                Array.Clear(outPcmBytes, 0, outByteCount);
                            }
                            else
                            {
                                int inByteCount = (int)numFrames * fmt.BlockAlign;
                                if (scratchBytes.Length < inByteCount) scratchBytes = new byte[inByteCount * 2];
                                Marshal.Copy(pData, scratchBytes, 0, inByteCount);
                                ConvertToPcm16(
                                    scratchBytes,
                                    (int)numFrames,
                                    fmt,
                                    outPcmBytes,
                                    outChannels,
                                    ref maxRawPeak,
                                    ref clippedSamples);
                            }

                            bw.Write(outPcmBytes, 0, outByteCount);
                            totalFramesCaptured += numFrames;

                            captureService.ReleaseBuffer(numFrames);

                            hr = captureService.GetNextPacketSize(out packetLength);
                            if (hr != 0) break;
                        }
                    }

                    double actualDurationSec = sw.Elapsed.TotalSeconds;
                    stopRender.Set();
                    stopJitter.Set();
                    captureAudioClient.Stop();

                    // Write finalized WAV header
                    long dataBytes = totalFramesCaptured * outChannels * 2;
                    fs.Seek(0, SeekOrigin.Begin);
                    WriteWavHeader(bw, outSampleRate, outChannels, outBitsPerSample, (uint)dataBytes);
                    bw.Flush();

                    if (renderThread != null) renderThread.Join(1000);
                    if (jitterThread != null) jitterThread.Join(1000);

                    // Build telemetry JSON
                    string telemetryJson = BuildTelemetryJson(
                        mode, resolvedId, deviceName, adapterName, fmt,
                        outSampleRate, outChannels, actualDurationSec, totalFramesCaptured,
                        defaultPeriodHns / 10000.0, minPeriodHns / 10000.0, capBufFrames,
                        toneHz, testPattern, totalPackets, silentPacketCount, discontinuityCount,
                        timestampErrorCount, maxPacketGapMs, maxRawPeak, clippedSamples,
                        avgTimerJitterMs, maxTimerJitterMs, timerSamples,
                        wasapiEvents, jitterSpikes);

                    if (!string.IsNullOrEmpty(outTelemetry))
                    {
                        File.WriteAllText(outTelemetry, telemetryJson, new UTF8Encoding(false));
                    }
                    Console.WriteLine(telemetryJson);
                }

                Marshal.ReleaseComObject(captureService);
                return 0;
            }
            finally
            {
                stopRender.Set();
                stopJitter.Set();
                timeEndPeriod(1);
                if (pMixFmt != IntPtr.Zero) CoTaskMemFree(pMixFmt);
                if (pRenderFmt != IntPtr.Zero) CoTaskMemFree(pRenderFmt);
                if (renderService != null) Marshal.ReleaseComObject(renderService);
                if (anchorRenderClient != null) Marshal.ReleaseComObject(anchorRenderClient);
                Marshal.ReleaseComObject(captureAudioClient);
                Marshal.ReleaseComObject(device);
            }
        }

        private static void FillToneBuffer(
            IntPtr pData, uint frames, int channels, bool isFloat, int bitsPerSample,
            double sampleRate, double toneHz, string testPattern, ref long sampleIndex, ref double phase, int fadeSamples, long totalSamples)
        {
            const double amplitude = 0.25; // -12 dBFS clean test signal
            int bytesPerSample = bitsPerSample / 8;
            int totalBytes = (int)frames * channels * bytesPerSample;
            byte[] buf = new byte[totalBytes];
            int offset = 0;

            for (uint f = 0; f < frames; f++)
            {
                double env = 1.0;
                if (sampleIndex < fadeSamples)
                {
                    env = (double)sampleIndex / fadeSamples;
                }
                else if (sampleIndex > totalSamples - fadeSamples)
                {
                    long rem = totalSamples - sampleIndex;
                    env = rem > 0 ? ((double)rem / fadeSamples) : 0.0;
                }

                double freq = toneHz > 0 ? toneHz : 440.0;
                if (testPattern == "sweep")
                {
                    // Smooth logarithmic sweep from 180 Hz -> 1800 Hz
                    double progress = totalSamples > 0 ? Math.Max(0.0, Math.Min(1.0, (double)sampleIndex / totalSamples)) : 0.0;
                    freq = 180.0 * Math.Pow(10.0, progress);
                }
                else if (testPattern == "wakeup")
                {
                    // 3.5s cycle: 1.5s smooth 330 Hz tone + 2.0s complete silence (triggers codec sleep/wake 'puf' pops!)
                    freq = 330.0;
                    double tInCycle = (sampleIndex / sampleRate) % 3.5;
                    if (tInCycle >= 1.5)
                    {
                        env = 0.0;
                    }
                    else
                    {
                        double edge = 0.025;
                        if (tInCycle < edge) env = Math.Min(env, tInCycle / edge);
                        else if (tInCycle > 1.5 - edge) env = Math.Min(env, (1.5 - tInCycle) / edge);
                    }
                }

                phase += (2.0 * Math.PI * freq) / sampleRate;
                if (phase > 2.0 * Math.PI) phase -= 2.0 * Math.PI;
                double val = Math.Sin(phase) * amplitude * env;
                sampleIndex++;

                for (int c = 0; c < channels; c++)
                {
                    if (isFloat && bitsPerSample == 32)
                    {
                        byte[] fb = BitConverter.GetBytes((float)val);
                        Buffer.BlockCopy(fb, 0, buf, offset, 4);
                        offset += 4;
                    }
                    else if (!isFloat && bitsPerSample == 16)
                    {
                        short s = (short)Math.Max(-32768, Math.Min(32767, (int)Math.Round(val * 32767.0)));
                        buf[offset++] = (byte)(s & 0xFF);
                        buf[offset++] = (byte)((s >> 8) & 0xFF);
                    }
                    else if (!isFloat && bitsPerSample == 32)
                    {
                        int iv = (int)(val * 2147483647.0);
                        byte[] ib = BitConverter.GetBytes(iv);
                        Buffer.BlockCopy(ib, 0, buf, offset, 4);
                        offset += 4;
                    }
                    else
                    {
                        offset += bytesPerSample;
                    }
                }
            }
            Marshal.Copy(buf, 0, pData, totalBytes);
        }

        private static void ConvertToPcm16(
            byte[] src, int numFrames, MixFormatInfo fmt, byte[] dst, int outChannels,
            ref double maxRawPeak, ref long clippedSamples)
        {
            int inCh = fmt.Channels;
            int bps = fmt.BitsPerSample;
            int bytesPerSample = bps / 8;
            int dstIdx = 0;

            for (int f = 0; f < numFrames; f++)
            {
                int frameOffset = f * fmt.BlockAlign;
                double left = 0.0;
                double right = 0.0;

                for (int c = 0; c < inCh; c++)
                {
                    int sampleOff = frameOffset + c * bytesPerSample;
                    double s = 0.0;
                    if (fmt.IsFloat && bps == 32)
                    {
                        s = BitConverter.ToSingle(src, sampleOff);
                    }
                    else if (!fmt.IsFloat && bps == 16)
                    {
                        s = BitConverter.ToInt16(src, sampleOff) / 32768.0;
                    }
                    else if (!fmt.IsFloat && bps == 24)
                    {
                        int v = src[sampleOff] | (src[sampleOff + 1] << 8) | ((sbyte)src[sampleOff + 2] << 16);
                        s = v / 8388608.0;
                    }
                    else if (!fmt.IsFloat && bps == 32)
                    {
                        s = BitConverter.ToInt32(src, sampleOff) / 2147483648.0;
                    }

                    double absS = Math.Abs(s);
                    if (absS > maxRawPeak) maxRawPeak = absS;
                    if (absS >= 0.995) clippedSamples++;

                    if (inCh == 1)
                    {
                        left = s;
                        right = s;
                    }
                    else if (c == 0) left += s;
                    else if (c == 1) right += s;
                    else if (c == 2) { left += s * 0.707; right += s * 0.707; }
                    else if (c % 2 == 0) left += s * 0.5;
                    else right += s * 0.5;
                }

                if (outChannels == 1)
                {
                    short v = ClampToInt16(left);
                    dst[dstIdx++] = (byte)(v & 0xFF);
                    dst[dstIdx++] = (byte)((v >> 8) & 0xFF);
                }
                else
                {
                    short vl = ClampToInt16(left);
                    short vr = ClampToInt16(right);
                    dst[dstIdx++] = (byte)(vl & 0xFF);
                    dst[dstIdx++] = (byte)((vl >> 8) & 0xFF);
                    dst[dstIdx++] = (byte)(vr & 0xFF);
                    dst[dstIdx++] = (byte)((vr >> 8) & 0xFF);
                }
            }
        }

        private static short ClampToInt16(double v)
        {
            if (v > 1.0) v = 1.0;
            if (v < -1.0) v = -1.0;
            int iv = (int)Math.Round(v * 32767.0);
            if (iv > 32767) return 32767;
            if (iv < -32768) return -32768;
            return (short)iv;
        }

        private static void WriteWavHeader(BinaryWriter bw, int sampleRate, int channels, int bitsPerSample, uint dataLength)
        {
            int blockAlign = channels * (bitsPerSample / 8);
            int byteRate = sampleRate * blockAlign;
            bw.Write(Encoding.ASCII.GetBytes("RIFF"));
            bw.Write((uint)(36 + dataLength));
            bw.Write(Encoding.ASCII.GetBytes("WAVE"));
            bw.Write(Encoding.ASCII.GetBytes("fmt "));
            bw.Write((uint)16);
            bw.Write((ushort)1); // PCM
            bw.Write((ushort)channels);
            bw.Write((uint)sampleRate);
            bw.Write((uint)byteRate);
            bw.Write((ushort)blockAlign);
            bw.Write((ushort)bitsPerSample);
            bw.Write(Encoding.ASCII.GetBytes("data"));
            bw.Write(dataLength);
        }

        private static string BuildTelemetryJson(
            string mode, string deviceId, string deviceName, string adapterName, MixFormatInfo fmt,
            int outSampleRate, int outChannels, double actualDurationSec, long totalFrames,
            double defaultPeriodMs, double minPeriodMs, uint bufferFrames, double toneHz, string testPattern,
            int totalPackets, int silentPackets, int discontinuities, int timestampErrors,
            double maxPacketGapMs, double maxRawPeak, long clippedSamples,
            double avgTimerJitterMs, double maxTimerJitterMs, long timerSamples,
            List<TelemetryEvent> wasapiEvents, List<TelemetryEvent> jitterSpikes)
        {
            double audioDurSec = outSampleRate > 0 ? ((double)totalFrames / outSampleRate) : 0.0;
            double clockDriftPpm = (actualDurationSec > 1.0 && audioDurSec > 0.0)
                ? (((audioDurSec - actualDurationSec) / actualDurationSec) * 1000000.0)
                : 0.0;
            var sb = new StringBuilder();
            sb.Append("{");
            sb.Append("\"mode\":").Append(JsonString(mode)).Append(",");
            sb.Append("\"deviceId\":").Append(JsonString(deviceId)).Append(",");
            sb.Append("\"deviceName\":").Append(JsonString(deviceName)).Append(",");
            sb.Append("\"adapterName\":").Append(JsonString(adapterName)).Append(",");
            sb.Append("\"mixSampleRate\":").Append(fmt.SampleRate).Append(",");
            sb.Append("\"mixChannels\":").Append(fmt.Channels).Append(",");
            sb.Append("\"mixBitsPerSample\":").Append(fmt.BitsPerSample).Append(",");
            sb.Append("\"mixFormat\":").Append(JsonString(fmt.FormatLabel)).Append(",");
            sb.Append("\"wavSampleRate\":").Append(outSampleRate).Append(",");
            sb.Append("\"wavChannels\":").Append(outChannels).Append(",");
            sb.Append("\"durationSec\":").Append(FormatDouble(actualDurationSec)).Append(",");
            sb.Append("\"totalFrames\":").Append(totalFrames).Append(",");
            sb.Append("\"audioDurationSec\":").Append(FormatDouble(audioDurSec)).Append(",");
            sb.Append("\"clockDriftPpm\":").Append(FormatDouble(clockDriftPpm)).Append(",");
            sb.Append("\"defaultPeriodMs\":").Append(FormatDouble(defaultPeriodMs)).Append(",");
            sb.Append("\"minPeriodMs\":").Append(FormatDouble(minPeriodMs)).Append(",");
            sb.Append("\"bufferFrames\":").Append(bufferFrames).Append(",");
            sb.Append("\"toneHz\":").Append(FormatDouble(toneHz)).Append(",");
            sb.Append("\"testPattern\":").Append(JsonString(testPattern)).Append(",");
            sb.Append("\"totalPackets\":").Append(totalPackets).Append(",");
            sb.Append("\"silentPackets\":").Append(silentPackets).Append(",");
            sb.Append("\"wasapiDiscontinuities\":").Append(discontinuities).Append(",");
            sb.Append("\"wasapiTimestampErrors\":").Append(timestampErrors).Append(",");
            sb.Append("\"maxPacketGapMs\":").Append(FormatDouble(maxPacketGapMs)).Append(",");
            sb.Append("\"maxRawPeak\":").Append(FormatDouble(maxRawPeak)).Append(",");
            sb.Append("\"clippedSamples\":").Append(clippedSamples).Append(",");
            sb.Append("\"avgTimerJitterMs\":").Append(FormatDouble(avgTimerJitterMs)).Append(",");
            sb.Append("\"maxTimerJitterMs\":").Append(FormatDouble(maxTimerJitterMs)).Append(",");
            sb.Append("\"timerSamples\":").Append(timerSamples).Append(",");
            sb.Append("\"wasapiEvents\":[");
            AppendEvents(sb, wasapiEvents);
            sb.Append("],\"jitterSpikes\":[");
            AppendEvents(sb, jitterSpikes);
            sb.Append("]}");
            return sb.ToString();
        }

        private static void AppendEvents(StringBuilder sb, List<TelemetryEvent> list)
        {
            for (int i = 0; i < list.Count; i++)
            {
                if (i > 0) sb.Append(",");
                var e = list[i];
                sb.Append("{\"timeSec\":").Append(FormatDouble(e.TimeSec))
                  .Append(",\"type\":").Append(JsonString(e.Type))
                  .Append(",\"valueMs\":").Append(FormatDouble(e.ValueMs))
                  .Append(",\"detail\":").Append(JsonString(e.Detail)).Append("}");
            }
        }

        private static string FormatDouble(double d)
        {
            if (double.IsNaN(d) || double.IsInfinity(d)) return "0";
            return d.ToString("0.####", CultureInfo.InvariantCulture);
        }

        private static string JsonString(string s)
        {
            if (s == null) return "\"\"";
            var sb = new StringBuilder(s.Length + 2);
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u" + ((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
