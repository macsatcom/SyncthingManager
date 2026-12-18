  (function(){
    // Throttle: at most one refresh every 3 s, none while the tab is hidden.
    var MIN_GAP = 3000, last = 0, timer = null, pending = false;
    function fire(){
      timer = null;
      if (document.hidden) { pending = true; return; }
      pending = false; last = Date.now();
      htmx.trigger(document.body, 'refresh');
    }
    function refresh(){
      if (timer) return;
      timer = setTimeout(fire, Math.max(300, MIN_GAP - (Date.now() - last)));
    }
    document.addEventListener('visibilitychange', function(){ if (!document.hidden && pending) refresh(); });
    var es = new EventSource('/events/stream');
    ['state','ConfigSaved','FolderSummary','DeviceConnected','DeviceDisconnected','PendingDevicesChanged','PendingFoldersChanged','notification']
      .forEach(function(k){ es.addEventListener(k, refresh); });
    // A 401 (expired session) closes the stream for good; reload so the auth redirect applies.
    es.onerror = function(){ if (es.readyState === EventSource.CLOSED) setTimeout(function(){ location.reload(); }, 5000); };
  })();
