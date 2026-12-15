/* api.js - all server calls go through PI.api.call, which wraps $.ajax (the 2011 idiom: jqXHR + done/fail). */
(function ($) {
    var pending = 0;

    function busy(delta) {
        pending += delta;
        if (pending > 0) { $('#busy').show(); } else { pending = 0; $('#busy').hide(); }
    }

    PI.api = {
        // Returns a jQuery Deferred.  Resolves with data, rejects with {code, message, status}.
        call: function (name, params, opts) {
            var dfd = $.Deferred();
            opts = opts || {};
            busy(1);
            $.ajax({
                url: 'api/' + name,
                type: 'POST',
                contentType: 'application/json; charset=utf-8',
                dataType: 'json',
                data: JSON.stringify(params || {}),
                cache: false,
                timeout: 20000,
                beforeSend: function (xhr) {
                    if (PI.state.token) { xhr.setRequestHeader('X-Session', PI.state.token); }
                }
            }).done(function (res) {
                if (res && res.ok) { dfd.resolve(res.data); } else { dfd.reject(PI.api.toError(res, 200)); }
            }).fail(function (xhr, textStatus) {
                var res = null;
                try { res = $.parseJSON(xhr.responseText); } catch (e) { res = null; }
                var err = res && res.error ? { code: res.error.code, message: res.error.message, status: xhr.status } :
                    { code: 'NETWORK', message: textStatus === 'timeout' ? 'The server took too long to respond. Please try again.' :
                        'The server is not reachable. Check that the application is running and try again.', status: xhr.status };
                if (!opts.quiet && (err.code === 'AUTH_REQUIRED' || err.code === 'SESSION_EXPIRED')) {
                    PI.auth.expired(err.message);
                }
                dfd.reject(err);
            }).always(function () { busy(-1); });
            return dfd.promise();
        },

        toError: function (res, status) {
            return { code: res && res.error ? res.error.code : 'BAD_RESPONSE', message: res && res.error ? res.error.message : 'Unexpected response from the server', status: status };
        },

        // Convenience: call, show errors in the banner, run success callback
        run: function (name, params, onOk, onFail) {
            return PI.api.call(name, params).done(function (d) { if (onOk) { onOk(d); } })
                .fail(function (e) {
                    if (e.code === 'SESSION_EXPIRED' || e.code === 'AUTH_REQUIRED') { return; }
                    if (onFail) { onFail(e); } else { PI.say('error', e.message); }
                });
        }
    };

    PI.auth = {
        login: function (username, password) {
            return PI.api.call('auth.login', { username: username, password: password }, { quiet: true }).done(function (d) {
                PI.state.token = d.token;
                PI.state.user = d.user;
                PI.state.sessionMinutes = d.session_minutes;
                try { window.sessionStorage.setItem('pi.token', d.token); } catch (e) { /* storage unavailable: stay in memory */ }
            });
        },
        restore: function () {
            var t = null;
            try { t = window.sessionStorage.getItem('pi.token'); } catch (e) { t = null; }
            if (!t) { return $.Deferred().reject().promise(); }
            PI.state.token = t;
            return PI.api.call('auth.me', {}, { quiet: true }).done(function (u) { PI.state.user = u; }).fail(function () { PI.auth.clear(); });
        },
        clear: function () {
            PI.state.token = null;
            PI.state.user = null;
            try { window.sessionStorage.removeItem('pi.token'); } catch (e) { /* ignore */ }
        },
        logout: function () {
            return PI.api.call('auth.logout', {}, { quiet: true }).always(function () { PI.auth.clear(); PI.app.showLogin(); });
        },
        expired: function (msg) {
            if (!PI.state.token) { return; }
            PI.auth.clear();
            PI.app.showLogin(msg || 'Your session has ended. Please sign in again.');
        }
    };
})(jQuery);
