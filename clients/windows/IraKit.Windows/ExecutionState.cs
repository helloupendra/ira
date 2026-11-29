using System.Collections.Concurrent;
using System.Runtime.InteropServices;

namespace IraKit;

/// <summary>
/// Holds the PC awake with <c>SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)</c>,
/// never <c>ES_DISPLAY_REQUIRED</c>: the screen still turns off and the PC stays locked, only
/// its sleep on its own is held off. Closing a laptop's lid or pressing the power button still
/// sleeps it; Windows lets no app stop that. <c>powercfg /requests</c> lists Ira under SYSTEM
/// while it holds.
/// <para>
/// Windows keeps this state per thread and drops it when the thread ends, so every call is
/// made on one thread of its own that lives as long as Ira, never on a pool thread that comes
/// and goes.
/// </para>
/// </summary>
public sealed class ExecutionState : IAwakeRequest, IDisposable
{
    private const uint ES_CONTINUOUS = 0x80000000, ES_SYSTEM_REQUIRED = 0x00000001;

    private readonly BlockingCollection<bool> _wanted = new();
    private readonly Thread _thread;

    public ExecutionState()
    {
        _thread = new Thread(Run) { IsBackground = true, Name = "Ira keep-awake" };
        _thread.Start();
    }

    public void Set(bool awake)
    {
        try
        {
            _wanted.Add(awake);
        }
        catch (InvalidOperationException)
        {
            // Ira is quitting: the thread has let go already.
        }
    }

    private void Run()
    {
        foreach (var awake in _wanted.GetConsumingEnumerable())
        {
            // 0 means Windows refused; there is nothing better to do than try again on the next change.
            _ = SetThreadExecutionState(awake ? ES_CONTINUOUS | ES_SYSTEM_REQUIRED : ES_CONTINUOUS);
        }
        _ = SetThreadExecutionState(ES_CONTINUOUS);
    }

    /// <summary>Lets go and ends the thread. The collection is not disposed: a late <see cref="Set"/> just finds it closed.</summary>
    public void Dispose()
    {
        _wanted.CompleteAdding();
        _thread.Join(TimeSpan.FromSeconds(2));
    }

    [DllImport("kernel32.dll")]
    private static extern uint SetThreadExecutionState(uint flags);
}
