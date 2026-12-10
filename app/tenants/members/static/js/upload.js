/* Member document upload (ADR-0022 §D4).
 *
 * Flow:
 *   1. POST /members/<id>/documents/presign {kind, content_type, size_bytes}
 *      -> {key, url, expires_in}
 *   2. PUT <url> with the raw file bytes.
 *   3. Compute SHA-256 of the file in the browser.
 *   4. POST /members/<id>/documents/complete {key, checksum_sha256}
 *      -> 201 {id, kind, size_bytes, ...}
 *   5. Reload the page.
 *
 * Errors are shown in #doc-progress. The upload button is disabled
 * while an upload is in flight.
 */
(function () {
    "use strict";

    function sha256Hex(buffer) {
        return crypto.subtle.digest("SHA-256", buffer).then(function (hash) {
            var bytes = new Uint8Array(hash);
            var out = "";
            for (var i = 0; i < bytes.length; i++) {
                out += bytes[i].toString(16).padStart(2, "0");
            }
            return out;
        });
    }

    function setStatus(el, message, cls) {
        if (!el) return;
        el.textContent = message;
        el.className = "small mt-2 " + (cls || "text-muted");
    }

    function readJson(response) {
        return response.json().then(
            function (body) {
                return { status: response.status, body: body };
            },
            function () {
                return { status: response.status, body: null };
            }
        );
    }

    function errorMessage(res, fallback) {
        if (res && res.body && res.body.error) {
            return res.body.error.message ||
                res.body.error.code ||
                fallback;
        }
        return fallback;
    }

    document.addEventListener("DOMContentLoaded", function () {
        var section = document.getElementById("documents-section");
        if (!section) return;

        var btn = document.getElementById("doc-upload-btn");
        var kindEl = document.getElementById("doc-kind");
        var fileEl = document.getElementById("doc-file");
        var progress = document.getElementById("doc-progress");
        if (!btn || !kindEl || !fileEl) return;

        var csrf = section.getAttribute("data-csrf") || "";
        var presignUrl = btn.getAttribute("data-presign-url");
        var completeUrl = btn.getAttribute("data-complete-url");

        btn.addEventListener("click", function (event) {
            event.preventDefault();

            var file = fileEl.files && fileEl.files[0];
            if (!file) {
                setStatus(progress, "Choose a file first.", "text-danger");
                return;
            }

            var kind = kindEl.value;
            btn.disabled = true;
            setStatus(progress, "Requesting upload URL\u2026", "text-muted");

            var key = null;

            fetch(presignUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrf
                },
                body: JSON.stringify({
                    kind: kind,
                    content_type: file.type,
                    size_bytes: file.size
                })
            })
                .then(readJson)
                .then(function (res) {
                    if (res.status !== 200) {
                        throw new Error(errorMessage(res, "Presign failed."));
                    }
                    key = res.body.key;
                    setStatus(
                        progress,
                        "Uploading " + file.name + "\u2026",
                        "text-muted"
                    );
                    return fetch(res.body.url, {
                        method: "PUT",
                        headers: { "Content-Type": file.type },
                        body: file
                    });
                })
                .then(function (putResp) {
                    if (!putResp.ok) {
                        throw new Error("Upload failed (" + putResp.status + ").");
                    }
                    setStatus(progress, "Verifying\u2026", "text-muted");
                    return file.arrayBuffer();
                })
                .then(function (buf) {
                    return sha256Hex(buf);
                })
                .then(function (checksum) {
                    return fetch(completeUrl, {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/json",
                            "X-CSRFToken": csrf
                        },
                        body: JSON.stringify({
                            key: key,
                            checksum_sha256: checksum
                        })
                    }).then(readJson);
                })
                .then(function (res) {
                    if (res.status !== 201 && res.status !== 200) {
                        throw new Error(
                            errorMessage(res, "Could not record the document.")
                        );
                    }
                    setStatus(progress, "Uploaded. Reloading\u2026", "text-success");
                    window.location.reload();
                })
                .catch(function (err) {
                    setStatus(
                        progress,
                        err && err.message ? err.message : "Upload failed.",
                        "text-danger"
                    );
                    btn.disabled = false;
                });
        });
    });
})();