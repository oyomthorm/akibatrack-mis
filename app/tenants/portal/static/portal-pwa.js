// portal-pwa.js -- Phase 8.5b.
// IndexedDB queue + JS-driven loan-apply form submit for offline capture.
//
// The form on /portal/loans/new is a native POST to /portal/loans/new
// (server-rendered). This module intercepts the submit event, remaps
// fields (requested_amount -> amount, requested_term_months ->
// term_months), and POSTs JSON to /portal/api/loans -- the endpoint
// that carries idempotency (added in 8.5a). On network failure or 5xx,
// the payload is enqueued to IndexedDB for later retry (8.5c).
//
// Fallback: if this script fails to load, the form retains its native
// method="post" action and posts to /portal/loans/new directly -- the
// same behavior as before 8.5b. No data is lost; only the offline
// capture is unavailable.

(function () {
  'use strict';

  var DB_NAME = 'sacco-portal';
  var DB_VERSION = 1;
  var QUEUE_STORE = 'queue';
  var _dbPromise = null;
  var MAX_DRAIN_ATTEMPTS = 3;
  var _draining = false;

  function openDB() {
    if (_dbPromise) return _dbPromise;
    _dbPromise = new Promise(function (resolve, reject) {
      var req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function (event) {
        var db = event.target.result;
        if (!db.objectStoreNames.contains(QUEUE_STORE)) {
          var store = db.createObjectStore(QUEUE_STORE, {
            keyPath: 'id', autoIncrement: true,
          });
          store.createIndex('created_at', 'created_at');
        }
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
    return _dbPromise;
  }

  function enqueue(payload) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(QUEUE_STORE, 'readwrite');
        var store = tx.objectStore(QUEUE_STORE);
        var item = Object.assign({}, payload, {
          created_at: Date.now(),
          attempts: 0,
          last_error: null,
          status: 'pending',
        });
        var req = store.add(item);
        req.onsuccess = function () { resolve(req.result); };
        req.onerror = function () { reject(req.error); };
      });
    });
  }

  function listQueue() {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(QUEUE_STORE, 'readonly');
        var store = tx.objectStore(QUEUE_STORE);
        var req = store.getAll();
        req.onsuccess = function () { resolve(req.result || []); };
        req.onerror = function () { reject(req.error); };
      });
    });
  }

  function removeItem(id) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(QUEUE_STORE, 'readwrite');
        var store = tx.objectStore(QUEUE_STORE);
        var req = store.delete(id);
        req.onsuccess = function () { resolve(true); };
        req.onerror = function () { reject(req.error); };
      });
    });
  }

  function updateItem(id, patch) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(QUEUE_STORE, "readwrite");
        var store = tx.objectStore(QUEUE_STORE);
        var getReq = store.get(id);
        getReq.onsuccess = function () {
          var item = getReq.result;
          if (!item) { resolve(false); return; }
          Object.assign(item, patch);
          var putReq = store.put(item);
          putReq.onsuccess = function () { resolve(true); };
          putReq.onerror = function () { reject(putReq.error); };
        };
        getReq.onerror = function () { reject(getReq.error); };
      });
    });
  }

  function uuid() {
    if (window.crypto && crypto.randomUUID) {
      return crypto.randomUUID();
    }
    var rnd = new Uint8Array(16);
    crypto.getRandomValues(rnd);
    rnd[6] = (rnd[6] & 0x0f) | 0x40;
    rnd[8] = (rnd[8] & 0x3f) | 0x80;
    var hex = Array.prototype.map.call(rnd, function (b) {
      return b.toString(16).padStart(2, '0');
    }).join('');
    return hex.substring(0, 8) + '-' + hex.substring(8, 12) + '-'
         + hex.substring(12, 16) + '-' + hex.substring(16, 20) + '-'
         + hex.substring(20);
  }

  function formToPayload(formEl) {
    var fd = new FormData(formEl);
    return {
      product_id: parseInt(fd.get('product_id'), 10),
      amount: String(fd.get('requested_amount') || '').trim(),
      term_months: parseInt(fd.get('requested_term_months'), 10),
      purpose: String(fd.get('purpose') || '').trim() || null,
      idempotency_key: uuid(),
    };
  }

  function showBanner(message, tone) {
    if (!document.body) {
      console.warn('PWA: no document.body for banner');
      return;
    }
    var el = document.getElementById('pwa-banner');
    if (el && el.parentNode) el.parentNode.removeChild(el);
    el = document.createElement('div');
    el.id = 'pwa-banner';
    el.style.cssText = 'position:fixed;top:0;left:0;right:0;padding:12px 16px;'
      + 'text-align:center;font-weight:600;z-index:9999;'
      + 'font-family:system-ui,sans-serif;font-size:14px;'
      + 'box-shadow:0 2px 6px rgba(0,0,0,0.15);';
    el.textContent = message;
    el.style.background = (tone === 'error') ? '#dc2626' : '#16a34a';
    el.style.color = '#ffffff';
    document.body.appendChild(el);
    var ttl = (tone === 'error') ? 5000 : 3000;
    setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, ttl);
  }

  function attachLoanForm(formEl) {
    formEl.addEventListener('submit', function (e) {
      e.preventDefault();

      var submitBtn = formEl.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;

      var payload = formToPayload(formEl);

      // Client-side validation: API would also reject these, but a
      // round trip is wasted if the field is obviously empty.
      if (!payload.product_id || isNaN(payload.product_id)) {
        showBanner('Please select a loan product.', 'error');
        if (submitBtn) submitBtn.disabled = false;
        return;
      }
      if (!payload.amount) {
        showBanner('Please enter an amount.', 'error');
        if (submitBtn) submitBtn.disabled = false;
        return;
      }
      if (!payload.term_months || isNaN(payload.term_months) || payload.term_months < 1) {
        showBanner('Please enter a valid term in months.', 'error');
        if (submitBtn) submitBtn.disabled = false;
        return;
      }

      fetch('/portal/api/loans', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        credentials: 'same-origin',
      })
      .then(function (resp) {
        if (resp.ok || resp.status === 409) {
          // Created or replay of a previously-processed key. Either
          // way the server has the application.
          showBanner('Application submitted.', 'success');
          window.location.href = '/portal/loans';
          return;
        }
        if (resp.status >= 500) {
          // Server error -- transient. Queue for retry.
          return enqueue({
            url: '/portal/api/loans',
            method: 'POST',
            body: payload,
          }).then(function () {
            showBanner('Server error. Application queued.', 'success');
            window.location.href = '/portal/loans';
          });
        }
        // 4xx -- validation/business error. Show inline, do not queue.
        return resp.json().catch(function () { return {}; }).then(function (b) {
          var msg = (b && b.message) || (b && b.error) || 'Submission failed.';
          showBanner(msg, 'error');
          if (submitBtn) submitBtn.disabled = false;
        });
      })
      .catch(function () {
        // Network failure -- offline or flaky. Queue.
        enqueue({
          url: '/portal/api/loans',
          method: 'POST',
          body: payload,
        }).then(function () {
          showBanner('You are offline. Application queued; will submit when connected.', 'success');
          window.location.href = '/portal/loans';
        }).catch(function (err) {
          console.error('PWA: queue failed', err);
          showBanner('Could not save your application. Please try again.', 'error');
          if (submitBtn) submitBtn.disabled = false;
        });
      });
    });
  }

  function backoffMs(attempts) {
    return Math.min(1000 * Math.pow(2, Math.max(0, attempts - 1)), 30000);
  }

  function drain() {
    if (_draining) return Promise.resolve({ skipped: "already-draining" });
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      return Promise.resolve({ skipped: "offline" });
    }
    if (location.pathname.indexOf("/portal/login") === 0) {
      return Promise.resolve({ skipped: "unauthenticated-page" });
    }
    _draining = true;
    return listQueue().then(function (all) {
      var pending = (all || []).filter(function (it) {
        return it && it.status === "pending";
      }).sort(function (a, b) {
        if (a.created_at !== b.created_at) return a.created_at - b.created_at;
        return a.id - b.id;
      });
      if (pending.length === 0) {
        _draining = false;
        return { success: 0, transient: 0, permanent: 0, unauthenticated: 0 };
      }
      var stats = { success: 0, transient: 0, permanent: 0, unauthenticated: 0 };
      var maxAttempts = 0;

      function step(idx) {
        if (idx >= pending.length) return Promise.resolve(stats);
        var item = pending[idx];
        return fetch(item.url, {
          method: item.method || "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(item.body),
          credentials: "same-origin",
        }).then(function (resp) {
          if (resp.redirected) {
            stats.unauthenticated++;
            return stats;
          }
          if (resp.ok || resp.status === 409) {
            return removeItem(item.id).then(function () {
              stats.success++;
              return step(idx + 1);
            });
          }
          if (resp.status === 401) {
            stats.unauthenticated++;
            return stats;
          }
          if (resp.status >= 500) {
            var nextAttempts = (item.attempts || 0) + 1;
            var nextStatus = nextAttempts >= MAX_DRAIN_ATTEMPTS ? "failed" : "pending";
            return updateItem(item.id, {
              attempts: nextAttempts,
              last_error: "server error",
              status: nextStatus,
            }).then(function () {
              stats.transient++;
              if (nextAttempts > maxAttempts) maxAttempts = nextAttempts;
              return stats;
            });
          }
          return updateItem(item.id, {
            status: "failed",
            last_error: "HTTP " + resp.status,
          }).then(function () {
            stats.permanent++;
            return step(idx + 1);
          });
        }, function () {
          var nextAttempts = (item.attempts || 0) + 1;
          var nextStatus = nextAttempts >= MAX_DRAIN_ATTEMPTS ? "failed" : "pending";
          return updateItem(item.id, {
            attempts: nextAttempts,
            last_error: "network error",
            status: nextStatus,
          }).then(function () {
            stats.transient++;
            if (nextAttempts > maxAttempts) maxAttempts = nextAttempts;
            return stats;
          });
        });
      }

      return step(0).then(function (finalStats) {
        _draining = false;
        if (finalStats.success > 0) {
          showBanner(finalStats.success + " queued application(s) submitted.", "success");
        }
        if (finalStats.transient > 0 && navigator.onLine) {
          setTimeout(function () {
            drain().catch(function (err) {
              console.warn("PWA: drain retry failed", err);
            });
          }, backoffMs(maxAttempts));
        }
        return finalStats;
      }, function (err) {
        _draining = false;
        throw err;
      });
    }, function (err) {
      _draining = false;
      throw err;
    });
  }

  window.addEventListener("online", function () {
    drain().catch(function (err) {
      console.warn("PWA: drain on online failed", err);
    });
  });

  document.addEventListener('DOMContentLoaded', function () {
    var form = document.querySelector('form[data-pwa-form="loan"]');
    if (form) attachLoanForm(form);
  });

  // Exposed for 8.5c (drain loop) and 8.5d (queue indicator).
  window.SaccoPWA = {
    enqueue: enqueue,
    listQueue: listQueue,
    removeItem: removeItem,
    showBanner: showBanner,
    drain: drain,
  };
})();
