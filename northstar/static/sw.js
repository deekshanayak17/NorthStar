self.addEventListener('push', event => {
  const data = event.data ? event.data.json() : {};
  event.waitUntil(self.registration.showNotification(data.title || 'Time to type your goal', {
    body: data.body || 'You can do it.',
    icon: '/static/icon-192.png',
    tag: 'oath',
    renotify: true,
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(clients.matchAll({type: 'window'}).then(async open => {
    if (!open.length) return clients.openWindow('/');
    await open[0].focus();
    return open[0].navigate('/').catch(() => {});
  }));
});
