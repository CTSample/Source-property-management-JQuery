/* app.js - shell: login, menu built from the user's permissions, screen navigation, idle timer. */
(function ($) {
    var current = null, idleTimer = null;

    PI.app = {
        showLogin: function (msg) {
            $('#appView').hide();
            $('#loginView').show();
            $('#loginMsg').text(msg || '');
            $('#loginPass').val('');
            $('#screen').empty();
            $('.ui-dialog-content').dialog('close');
            window.clearTimeout(idleTimer);
            window.setTimeout(function () { $('#loginUser').focus(); }, 50);
        },

        showApp: function () {
            $('#loginView').hide();
            $('#appView').show();
            var u = PI.state.user;
            $('#userInfo').text(u.full_name + ' (' + u.role + ')');
            PI.api.call('lookups.list').done(function (l) { PI.lookups = l; });
            PI.app.buildMenu();
            PI.app.armIdle();
            if (u.must_change) {
                PI.say('warn', 'You must change your password before you can continue.');
                PI.app.passwordDialog(true);
                return;
            }
            var first = PI.can('dashboard.view') ? 'dashboard' : PI.app.firstAllowed();
            PI.app.open(window.location.hash.replace('#', '') || first);
        },

        firstAllowed: function () {
            var found = null;
            $.each(PI.screens, function (name, s) { if (!found && (!s.perm || PI.can(s.perm)) && !s.hidden) { found = name; } });
            return found;
        },

        buildMenu: function () {
            var $m = $('#menu').empty(), groups = {}, order = [];
            $.each(PI.screens, function (name, s) {
                if (s.hidden || (s.perm && !PI.can(s.perm))) { return; }
                if (!groups[s.group]) { groups[s.group] = []; order.push(s.group); }
                groups[s.group].push(name);
            });
            $.each(order, function (i, g) {
                $m.append($('<li class="group"></li>').text(g));
                $.each(groups[g], function (j, name) {
                    $m.append($('<li></li>').attr('data-screen', name).text(PI.screens[name].title).click(function () { PI.app.open(name); }));
                });
            });
        },

        open: function (name, args) {
            var s = PI.screens[name];
            PI.clearSay();
            if (!s) { PI.say('error', 'That screen does not exist.'); return; }
            if (s.perm && !PI.can(s.perm)) {
                PI.say('error', 'You do not have permission to open ' + s.title + '.');
                return;
            }
            current = name;
            window.location.hash = name;
            $('#menu li').removeClass('active').filter('[data-screen="' + name + '"]').addClass('active');
            var $el = $('#screen').empty();
            $el.append($('<h2></h2>').text(s.title));
            s.render($el, args || {});
            PI.app.armIdle();
        },

        refresh: function () { if (current) { PI.app.open(current); } },

        // Warn the user and sign out when the session idles past the server's timeout
        armIdle: function () {
            window.clearTimeout(idleTimer);
            var ms = (PI.state.sessionMinutes || 20) * 60 * 1000;
            idleTimer = window.setTimeout(function () { PI.auth.expired('You were signed out after being idle.'); }, ms);
        },

        passwordDialog: function (forced) {
            var $d = PI.formDialog({
                title: 'Change password', width: 420,
                fields: [
                    { name: 'oldPassword', label: 'Current password', type: 'password', required: true },
                    { name: 'newPassword', label: 'New password', type: 'password', required: true, hint: 'At least 10 characters; 3 of: lower, upper, digit, symbol' },
                    { name: 'confirm', label: 'Confirm new password', type: 'password', required: true }
                ],
                onSave: function (d) {
                    if (d.newPassword !== d.confirm) { return $.Deferred().reject({ message: 'The new passwords do not match' }).promise(); }
                    return PI.api.call('auth.changePassword', { oldPassword: d.oldPassword, newPassword: d.newPassword });
                },
                done: function () {
                    PI.state.user.must_change = false;
                    PI.say('ok', 'Password changed.');
                    if (forced) { PI.app.showApp(); }
                }
            });
            return $d;
        }
    };

    $(function () {
        $('#loginBtn, #btnPassword, #btnLogout').button();

        $('#loginForm').submit(function (ev) {
            ev.preventDefault();
            var u = $.trim($('#loginUser').val()), p = $('#loginPass').val();
            if (!u || !p) { $('#loginMsg').text('Enter your user name and password.'); return; }
            $('#loginMsg').text('');
            PI.auth.login(u, p).done(function () { PI.app.showApp(); })
                .fail(function (e) { $('#loginMsg').text(e.message); $('#loginPass').val('').focus(); });
        });

        $('#btnLogout').click(function () { PI.auth.logout(); });
        $('#btnPassword').click(function () { PI.app.passwordDialog(false); });
        $(document).bind('click keydown', function () { if (PI.state.token) { PI.app.armIdle(); } });

        PI.auth.restore().done(function () { PI.app.showApp(); }).fail(function () { PI.app.showLogin(); });
    });
})(jQuery);
