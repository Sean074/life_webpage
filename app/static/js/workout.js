// Workout page: countdown timers, and set buttons that save without reloading the page.
// Without this script the set buttons still work as ordinary forms; the timers stay hidden.
(function () {
  'use strict';

  var running = null;   // only one countdown at a time
  var audio = null;
  var wakeLock = null;

  function beep() {
    if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
    if (!audio) return;
    var osc = audio.createOscillator();
    var gain = audio.createGain();
    osc.frequency.value = 880;
    gain.gain.value = 0.2;
    osc.connect(gain);
    gain.connect(audio.destination);
    osc.start();
    osc.stop(audio.currentTime + 0.4);
  }

  // Sound is only allowed after a tap, so the audio context is opened from one.
  function unlockAudio() {
    var Ctx = window.AudioContext || window.webkitAudioContext;
    if (!audio && Ctx) audio = new Ctx();
    if (audio && audio.state === 'suspended') audio.resume();
  }

  // Keep the phone's screen on while a countdown runs.
  function holdScreen() {
    if (!navigator.wakeLock || wakeLock) return;
    navigator.wakeLock.request('screen').then(function (lock) {
      if (!running) { lock.release(); return; }
      wakeLock = lock;
      lock.addEventListener('release', function () { wakeLock = null; });
    }).catch(function () {});
  }

  function stop(message) {
    if (!running) return;
    clearInterval(running.timer);
    running.clock.textContent = message || '';
    running = null;
    if (wakeLock) wakeLock.release();
  }

  // Counts down to a fixed end time, so a sleeping or throttled tab stays correct.
  function countdown(clock, seconds, label, lead) {
    stop();
    var now = Date.now();
    var state = { clock: clock, begin: now + lead * 1000, end: now + (lead + seconds) * 1000, started: !lead };
    function tick() {
      var t = Date.now();
      if (t < state.begin) {
        clock.textContent = 'ready ' + Math.ceil((state.begin - t) / 1000);
        return;
      }
      if (!state.started) { state.started = true; beep(); }
      var left = Math.ceil((state.end - t) / 1000);
      if (left <= 0) { stop(label ? 'go' : 'done'); beep(); return; }
      clock.textContent = (label ? label + ' ' : '') + left;
    }
    state.timer = setInterval(tick, 200);
    running = state;
    tick();
    holdScreen();
  }

  document.querySelectorAll('.workout-timer').forEach(function (box) {
    var clock = box.querySelector('.workout-clock');
    box.hidden = false;
    box.querySelectorAll('[data-start]').forEach(function (button) {
      button.addEventListener('click', function () {
        unlockAudio();
        if (running && running.button === button) { stop('stopped'); return; }
        countdown(clock, Number(button.dataset.start), button.dataset.label || '', Number(button.dataset.lead || 0));
        running.button = button;
      });
    });
  });

  function show(form, done) {
    form.dataset.done = done;
    form.querySelectorAll('[data-set]').forEach(function (button) {
      var n = Number(button.dataset.set);
      button.classList.toggle('on', n <= done);
      button.setAttribute('aria-pressed', n <= done ? 'true' : 'false');
      button.value = n === done ? n - 1 : n;
    });
    var finish = document.getElementById('finish-button');
    if (finish) {
      finish.disabled = !Array.prototype.some.call(document.querySelectorAll('.workout-sets'), function (f) {
        return Number(f.dataset.done) > 0;
      });
    }
  }

  document.querySelectorAll('.workout-sets').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!event.submitter) return;
      event.preventDefault();
      if (form.dataset.saving) return;
      unlockAudio();
      var before = Number(form.dataset.done);
      var sets = Number(event.submitter.value);
      var data = new FormData(form);
      data.set('sets', sets);
      var box = form.parentNode.querySelector('.workout-timer');
      var clock = box.querySelector('.workout-clock');
      form.dataset.saving = '1';
      // redirect: 'manual' so an expired login is an error here, not a login page read as success
      fetch(form.action, {
        method: 'POST', body: data, redirect: 'manual', headers: { 'X-Requested-With': 'fetch' }
      }).then(function (r) {
        if (r.status !== 204) throw new Error('not saved');
        show(form, sets);
        if (sets > before) countdown(clock, Number(box.dataset.rest), 'rest', 0);
      }).catch(function () {
        stop();
        clock.textContent = '! not saved, reload the page';
      }).then(function () { delete form.dataset.saving; });
    });
  });
})();
