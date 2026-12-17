  (function(){
    var t;
    function refresh(){ clearTimeout(t); t = setTimeout(function(){ htmx.trigger(document.body, 'refresh'); }, 300); }
    var es = new EventSource('/events/stream');
    ['state','ConfigSaved','FolderSummary','DeviceConnected','DeviceDisconnected','PendingDevicesChanged','PendingFoldersChanged']
      .forEach(function(k){ es.addEventListener(k, refresh); });
  })();
