using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net.WebSockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace ReproOwl
{
    /// <summary>The Player's side of the WebSocket. Everything here runs off the main thread; the agent drains the queues.</summary>
    public sealed class OwlLink : IDisposable
    {
        private readonly ClientWebSocket socket = new ClientWebSocket();
        private readonly CancellationTokenSource stop = new CancellationTokenSource();
        private readonly ConcurrentQueue<string> outbox = new ConcurrentQueue<string>();
        private readonly SemaphoreSlim waiting = new SemaphoreSlim(0);
        public readonly ConcurrentQueue<Dictionary<string, object>> Inbox = new ConcurrentQueue<Dictionary<string, object>>();
        public volatile bool Open;
        public volatile bool Lost;
        public volatile string Error;

        public OwlLink(Uri uri)
        {
            if (!uri.IsLoopback) throw new ArgumentException("ReproOwl only connects to this machine.");
            AppDomain.CurrentDomain.DomainUnload += Unloading;
            Task.Run(() => Run(uri));
        }

        // Scripts reloaded while the game plays: nobody disposes us then, and a thread that waits here would hold up the Editor for ever.
        private void Unloading(object sender, EventArgs e) => Dispose();

        private async Task Run(Uri uri)
        {
            try
            {
                await socket.ConnectAsync(uri, stop.Token);
                Open = true;
                Task send = Task.Run(Pump);
                var buffer = new byte[16384];
                while (!stop.IsCancellationRequested && socket.State == WebSocketState.Open)
                {
                    using (var whole = new MemoryStream())
                    {
                        WebSocketReceiveResult part;
                        do
                        {
                            part = await socket.ReceiveAsync(new ArraySegment<byte>(buffer), stop.Token);
                            if (part.MessageType == WebSocketMessageType.Close) return;
                            whole.Write(buffer, 0, part.Count);
                            if (whole.Length > 1 << 20) throw new InvalidDataException("Message too large");
                        } while (!part.EndOfMessage);
                        if (Json.Read(Encoding.UTF8.GetString(whole.ToArray())) is Dictionary<string, object> message) Inbox.Enqueue(message);
                    }
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception e) { Error = e.Message; }
            finally { Open = false; Lost = true; stop.Cancel(); }
        }

        private async Task Pump()
        {
            try
            {
                while (true)
                {
                    await waiting.WaitAsync(stop.Token);  // never a thread that sits and waits: Unity could not end it
                    if (outbox.TryDequeue(out string text)) await socket.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(text)), WebSocketMessageType.Text, true, stop.Token);
                }
            }
            catch (Exception e) when (e is OperationCanceledException || e is WebSocketException || e is ObjectDisposedException) { Lost = true; }
        }

        public void Send(string text)
        {
            if (stop.IsCancellationRequested) return;
            outbox.Enqueue(text);
            waiting.Release();
        }

        public void Dispose()
        {
            AppDomain.CurrentDomain.DomainUnload -= Unloading;
            stop.Cancel();
            socket.Abort();
        }
    }
}
