/* Blog post editor: formatting toolbar, image upload (button, paste, drop) and live preview.
   The post is still plain Markdown in the textarea; this only helps write it. No dependencies. */
(function () {
  'use strict';

  var root = document.getElementById('editor');
  if (!root) return;

  var ta = root.querySelector('textarea');
  var preview = root.querySelector('.editor-preview');
  var status = root.querySelector('.editor-status');
  var fileInput = root.querySelector('.editor-file');
  var toggle = root.querySelector('[data-cmd="preview"]');
  var WIDE = '(min-width: 900px)';

  function csrf() {
    return ta.form.querySelector('input[name="csrf_token"]').value;
  }

  function say(message) {
    status.textContent = message || '';
  }

  // A status message followed by small buttons, e.g. the size choices after an upload.
  function sayWithChoices(message, choices, onChoose) {
    say(message);
    choices.forEach(function (choice) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn';
      button.textContent = choice;
      button.addEventListener('click', function () { onChoose(choice); });
      status.appendChild(button);
    });
  }

  // ── Text editing ────────────────────────────────────────────────────────

  // Replace [start, end) with text, then select [selStart, selEnd). Uses insertText
  // where available so the browser's undo (Ctrl+Z) still works.
  function replaceRange(start, end, text, selStart, selEnd) {
    ta.focus();
    ta.setSelectionRange(start, end);
    var done = false;
    try { done = document.execCommand('insertText', false, text); } catch (e) { done = false; }
    if (!done) ta.setRangeText(text, start, end, 'end');
    ta.setSelectionRange(selStart, selEnd);
    schedulePreview();
  }

  // Wrap the selection in markers, or remove them if it is already wrapped.
  function wrap(before, after, placeholder) {
    var v = ta.value, s = ta.selectionStart, e = ta.selectionEnd;
    var wrapped = v.slice(s - before.length, s) === before && v.slice(e, e + after.length) === after;
    if (wrapped && before === '*') {
      // "*" also matches the inner star of "**bold**": only unwrap real italics.
      var stars = 0;
      while (v.charAt(s - 1 - stars) === '*') stars++;
      wrapped = stars === 1 || stars === 3;
    }
    if (wrapped) {
      replaceRange(s - before.length, e + after.length, v.slice(s, e), s - before.length, e - before.length);
      return;
    }
    var text = v.slice(s, e) || placeholder;
    replaceRange(s, e, before + text + after, s + before.length, s + before.length + text.length);
  }

  // Add a prefix to every selected line, or remove it if every line already has it.
  function prefixLines(make, pattern) {
    var v = ta.value;
    var start = v.lastIndexOf('\n', ta.selectionStart - 1) + 1;
    var end = v.indexOf('\n', ta.selectionEnd);
    if (end === -1) end = v.length;
    var lines = v.slice(start, end).split('\n');
    var all = lines.every(function (line) { return pattern.test(line); });
    var out = lines.map(function (line, i) {
      return all ? line.replace(pattern, '') : make(i) + line.replace(pattern, '');
    }).join('\n');
    replaceRange(start, end, out, start, start + out.length);
  }

  function link() {
    var v = ta.value, s = ta.selectionStart, e = ta.selectionEnd;
    var text = v.slice(s, e) || 'link text';
    var out = '[' + text + '](https://)';
    var urlStart = s + text.length + 3;
    replaceRange(s, e, out, urlStart, urlStart + 8);
  }

  function code() {
    var selected = ta.value.slice(ta.selectionStart, ta.selectionEnd);
    if (selected.indexOf('\n') !== -1) wrap('```\n', '\n```', 'code');
    else wrap('`', '`', 'code');
  }

  var commands = {
    bold: function () { wrap('**', '**', 'bold text'); },
    italic: function () { wrap('*', '*', 'italic text'); },
    mark: function () { wrap('==', '==', 'highlighted text'); },
    heading: function () { prefixLines(function () { return '## '; }, /^#{1,6} /); },
    bullets: function () { prefixLines(function () { return '- '; }, /^[-*] /); },
    numbers: function () { prefixLines(function (i) { return (i + 1) + '. '; }, /^\d+\. /); },
    quote: function () { prefixLines(function () { return '> '; }, /^> ?/); },
    link: link,
    code: code,
    image: function () { fileInput.click(); },
    size: cycleSize,
    preview: function () { setPreview(!root.classList.contains('previewing')); }
  };

  root.querySelector('.editor-toolbar').addEventListener('click', function (event) {
    var button = event.target.closest('[data-cmd]');
    if (button && commands[button.dataset.cmd]) commands[button.dataset.cmd]();
  });

  ta.addEventListener('keydown', function (event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
    var key = event.key.toLowerCase();
    if (key === 'b') { event.preventDefault(); commands.bold(); }
    if (key === 'i') { event.preventDefault(); commands.italic(); }
  });

  // ── Images ──────────────────────────────────────────────────────────────

  var SIZES = ['small', 'medium', 'full'];
  var SIZE_SUFFIX = /\s*\|\s*(small|medium|full)\s*$/i;

  // Every image in the text: where it is, its alt text (without the size word), its size and URL.
  function findImages() {
    var pattern = /!\[([^\]]*)\]\(([^)\s]*)[^)]*\)/g;
    var found = [], match;
    while ((match = pattern.exec(ta.value)) !== null) {
      var size = SIZE_SUFFIX.exec(match[1]);
      found.push({
        start: match.index,
        end: match.index + match[0].length,
        altEnd: match.index + 2 + match[1].length,
        alt: match[1].replace(SIZE_SUFFIX, ''),
        size: size ? size[1].toLowerCase() : 'full',
        url: match[2]
      });
    }
    return found;
  }

  // Rewrite the size word in an image's alt text: ![alt|small](url). "full" removes it.
  function setImageSize(image, size) {
    var alt = image.alt + (size === 'full' ? '' : '|' + size);
    var caret = image.start + 2 + alt.length;
    replaceRange(image.start + 2, image.altEnd, alt, caret, caret);
    say('Image size: ' + size + '.');
  }

  function offerSizes(url) {
    sayWithChoices('Image added. Size:', SIZES, function (size) {
      var image = findImages().filter(function (item) { return item.url === url; })[0];
      if (image) { setImageSize(image, size); offerSizes(url); status.firstChild.textContent = 'Image size: ' + size + '. Change:'; }
      else say('! That image is no longer in the text.');
    });
  }

  // Toolbar "size": step the image under the cursor through small, medium, full.
  function cycleSize() {
    var caret = ta.selectionStart;
    var image = findImages().filter(function (item) { return caret >= item.start && caret <= item.end; })[0];
    if (!image) { say('Put the cursor inside an image — ![alt](url) — then press size.'); return; }
    setImageSize(image, SIZES[(SIZES.indexOf(image.size) + 1) % SIZES.length]);
  }

  var uploads = 0;

  function upload(file) {
    uploads += 1;
    var placeholder = '![Uploading image ' + uploads + '…]()';
    var at = ta.selectionStart;
    // An image needs a blank line before it, or Markdown folds it into the list item or paragraph above.
    var before = ta.value.slice(0, at);
    var lead = before === '' || /\n\n$/.test(before) ? '' : (/\n$/.test(before) ? '\n' : '\n\n');
    var inserted = lead + placeholder + '\n\n';
    replaceRange(at, ta.selectionEnd, inserted, at + inserted.length, at + inserted.length);
    say('Uploading image…');

    function finish(text, message, url) {
      // On failure take the padding out too, leaving the text as it was.
      var target = text ? placeholder : inserted;
      var index = ta.value.indexOf(target);
      if (index === -1) { target = placeholder; index = ta.value.indexOf(target); }
      var caret = ta.selectionStart;
      if (index !== -1) {
        var shift = caret >= index + target.length ? text.length - target.length : 0;
        replaceRange(index, index + target.length, text, caret + shift, caret + shift);
      } else if (text) {
        replaceRange(caret, caret, text, caret + text.length, caret + text.length);
      }
      if (url) offerSizes(url);
      else say(message);
    }

    var data = new FormData();
    data.append('csrf_token', csrf());
    data.append('file', file, file.name || 'image.png');

    fetch(root.dataset.uploadUrl, { method: 'POST', body: data, credentials: 'same-origin' })
      .then(function (response) {
        return response.json().then(
          function (body) { return { ok: response.ok, body: body }; },
          function () { return { ok: false, body: {} }; }
        );
      })
      .then(function (result) {
        if (result.ok && result.body.url) {
          var alt = (file.name || 'image').replace(/\.[^.]*$/, '').replace(/[\[\]]/g, '');
          alt = alt.replace(/\|/g, '-');
          finish('![' + alt + '](' + result.body.url + ')', '', result.body.url);
        } else {
          finish('', '! ' + (result.body.error || 'Image upload failed. Are you still logged in?'));
        }
      })
      .catch(function () { finish('', '! Image upload failed. Check your connection.'); });
  }

  function imagesFrom(list) {
    return Array.prototype.filter.call(list || [], function (file) {
      return file && /^image\//.test(file.type);
    });
  }

  fileInput.addEventListener('change', function () {
    imagesFrom(fileInput.files).forEach(upload);
    fileInput.value = '';
  });

  ta.addEventListener('paste', function (event) {
    var images = imagesFrom(event.clipboardData && event.clipboardData.files);
    if (!images.length) return;          // ordinary text paste
    event.preventDefault();
    images.forEach(upload);
  });

  function hasFiles(event) {
    return event.dataTransfer && Array.prototype.indexOf.call(event.dataTransfer.types || [], 'Files') !== -1;
  }

  ta.addEventListener('dragover', function (event) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    root.classList.add('dragging');
  });
  ta.addEventListener('dragleave', function () { root.classList.remove('dragging'); });
  ta.addEventListener('drop', function (event) {
    root.classList.remove('dragging');
    if (!hasFiles(event)) return;
    event.preventDefault();
    var images = imagesFrom(event.dataTransfer.files);
    if (images.length) images.forEach(upload);
    else say('! Only image files can be dropped here.');
  });

  // ── Preview (rendered by the server, same sanitiser as the published post) ──

  var timer = null;
  var request = 0;

  function renderPreview() {
    var mine = ++request;
    var data = new URLSearchParams();
    data.append('csrf_token', csrf());
    data.append('body', ta.value);
    fetch(root.dataset.previewUrl, { method: 'POST', body: data, credentials: 'same-origin' })
      .then(function (response) {
        if (!response.ok) throw new Error('preview');
        return response.text();
      })
      .then(function (html) { if (mine === request) preview.innerHTML = html; })
      .catch(function () { if (mine === request) preview.textContent = 'Preview unavailable.'; });
  }

  function schedulePreview() {
    if (!root.classList.contains('previewing')) return;
    clearTimeout(timer);
    timer = setTimeout(renderPreview, 400);
  }

  function setPreview(on) {
    root.classList.toggle('previewing', on);
    preview.hidden = !on;
    toggle.setAttribute('aria-pressed', on ? 'true' : 'false');
    if (on) renderPreview();
  }

  ta.addEventListener('input', schedulePreview);

  // Side by side on a wide screen; on a phone the preview replaces the text until toggled back.
  if (window.matchMedia && window.matchMedia(WIDE).matches) setPreview(true);
})();
