// The gateway limits frame-src on this document so other Workbench embeds keep their own policy.
window.addEventListener('message', (event) => {
  if (
    window.parent === window ||
    event.source !== window.parent ||
    event.origin !== window.location.origin ||
    event.data?.type !== 'remote-dify-launch' ||
    typeof event.data.title !== 'string' ||
    typeof event.data.url !== 'string'
  ) return;

  let target;
  try {
    target = new URL(event.data.url);
  } catch {
    return;
  }
  if (
    !['http:', 'https:'].includes(target.protocol) ||
    target.hostname === window.location.hostname ||
    target.username ||
    target.password
  ) return;

  const frame = document.createElement('iframe');
  frame.title = event.data.title;
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-forms');
  frame.referrerPolicy = 'no-referrer';
  frame.src = target.href;
  document.body.replaceChildren(frame);
});
