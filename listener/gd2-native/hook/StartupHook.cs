using System.Diagnostics;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.DependencyInjection;

// SKIP_DB_INITIALIZATION skips migrations but leaves the application's hosted workers registered.
// Intercept host construction outside the checkout, before any hosted service can start.
public sealed class StartupHook : IObserver<DiagnosticListener>, IObserver<KeyValuePair<string, object?>>
{
    public static void Initialize() => DiagnosticListener.AllListeners.Subscribe(new StartupHook());

    public void OnNext(DiagnosticListener listener)
    {
        if (listener.Name == "Microsoft.Extensions.Hosting") listener.Subscribe(this);
    }

    public void OnNext(KeyValuePair<string, object?> ev)
    {
        if (ev.Key == "HostBuilding" && ev.Value is IHostBuilder builder)
            builder.ConfigureServices((_, services) =>
            {
                foreach (var entry in services.Where(s => s.ServiceType == typeof(IHostedService)).ToArray())
                    if (!WebHost(entry.ImplementationType)) services.Remove(entry);
            });
        if (ev.Key == "HostBuilt" && ev.Value is IHost host)
        {
            var service = host.Services.GetServices<IHostedService>().Single();
            if (!WebHost(service.GetType())) throw new InvalidOperationException();
            File.WriteAllText("/run/api/ready", "ok");
        }
    }

    static bool WebHost(Type? type) => type?.FullName == "Microsoft.AspNetCore.Hosting.GenericWebHostService"
        && type.Assembly.GetName().Name == "Microsoft.AspNetCore.Hosting";

    public void OnCompleted() { }
    public void OnError(Exception error) => throw error;
}
