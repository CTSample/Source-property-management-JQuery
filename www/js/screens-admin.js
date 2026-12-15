/* screens-admin.js - users, roles and permissions, configuration, lookups, audit and error logs. */
(function ($) {
    PI.screens.users = {
        title: 'Users', group: 'Administration', perm: 'admin.users',
        render: function ($el) {
            var roles = [];
            $el.append($('<div class="toolbar"></div>').append($('<button type="button">New user</button>').button().click(function () { edit(null); })));
            var $res = $('<div></div>').appendTo($el);
            function edit(u) {
                u = u || {};
                var f = [{ name: 'username', label: 'User name', required: true, max: 40, half: true, value: u.username },
                    { name: 'full_name', label: 'Full name', required: true, max: 80, half: true, value: u.full_name },
                    { name: 'email', label: 'Email', type: 'email', max: 120, value: u.email },
                    { name: 'role_code', label: 'Role', type: 'select', options: roles, required: true, value: u.role_code, blank: '', half: true },
                    { name: 'active', label: 'Active', type: 'checkbox', value: u.user_id ? u.active : 1 }];
                if (!u.user_id) { f.push({ name: 'password', label: 'Initial password', type: 'password', required: true, hint: 'At least 10 characters with three character classes; the user must change it at first sign-in' }); }
                var $d = PI.formDialog({ title: u.user_id ? 'Edit user ' + u.username : 'New user', fields: f, width: 520,
                    onSave: function (d) { if (u.user_id) { d.user_id = u.user_id; } return PI.api.call('admin.users.save', d); },
                    done: function () { PI.say('ok', 'User saved.'); load(); } });
                if (u.user_id) {
                    $d.closest('.ui-dialog').find('.ui-dialog-buttonset').prepend($('<button type="button">Reset password</button>').button().click(function () {
                        PI.formDialog({ title: 'Reset password for ' + u.username, width: 440, fields: [{ name: 'password', label: 'New password', type: 'password', required: true }],
                            onSave: function (d) { d.user_id = u.user_id; return PI.api.call('admin.users.resetPassword', d); }, done: function () { PI.say('ok', 'Password reset; the user must change it at next sign-in.'); } });
                    })).prepend($('<button type="button">Unlock</button>').button().click(function () {
                        PI.api.run('admin.users.unlock', { user_id: u.user_id }, function () { PI.say('ok', 'Account unlocked.'); $d.dialog('close'); load(); });
                    }));
                }
            }
            function load() {
                PI.api.run('admin.users.list', {}, function (rows) {
                    PI.grid($res, { columns: [{ key: 'username', label: 'User' }, { key: 'full_name', label: 'Name' }, { key: 'role_code', label: 'Role' }, { key: 'active', label: 'Active', bool: true },
                        { key: 'failed_count', label: 'Failed logins', int: true }, { key: 'locked_until', label: 'Locked until' }, { key: 'last_login', label: 'Last sign-in' }], rows: rows, onRow: edit });
                });
            }
            PI.api.run('admin.roles.list', {}, function (r) { roles = $.map(r.roles, function (x) { return { value: x.role_code, label: x.name }; }); load(); });
        }
    };

    PI.screens.roles = {
        title: 'Roles & permissions', group: 'Administration', perm: 'admin.roles',
        render: function ($el) {
            var $sel = $('<select id="roleSel"></select>'), $boxes = $('<div class="permgrid"></div>'), data;
            $el.append($('<div class="toolbar"></div>').append('<label for="roleSel">Role: </label>').append($sel)
                .append($('<button type="button" id="savePerms">Save permissions</button>').button().click(save)));
            $el.append($boxes);
            function show() {
                var role = $sel.val(), cur = null;
                $.each(data.roles, function (i, r) { if (r.role_code === role) { cur = r; } });
                $boxes.empty();
                var admin = role === 'ADMIN';
                $.each(data.all_perms, function (i, p) {
                    var id = 'pm' + i, $l = $('<label class="permitem"></label>').attr('title', p.description || '');
                    $l.append($('<input type="checkbox" />').attr({ id: id, value: p.perm }).prop('checked', admin || $.inArray(p.perm, cur.perms) >= 0).prop('disabled', admin)).append(' ' + p.perm);
                    $boxes.append($l);
                });
                $('#savePerms').button(admin ? 'disable' : 'enable');
            }
            function save() {
                var perms = [];
                $boxes.find('input:checked').each(function () { perms.push($(this).val()); });
                PI.api.run('admin.roles.setPermissions', { role_code: $sel.val(), perms: perms }, function () { PI.say('ok', 'Permissions saved. Users see the change at next sign-in.'); load(); });
            }
            function load() {
                PI.api.run('admin.roles.list', {}, function (r) {
                    data = r; var keep = $sel.val();
                    $sel.empty(); $.each(r.roles, function (i, x) { $sel.append($('<option></option>').val(x.role_code).text(x.name)); });
                    if (keep) { $sel.val(keep); }
                    show();
                });
            }
            $sel.change(show);
            load();
        }
    };

    PI.screens.config = {
        title: 'Configuration', group: 'Administration', perm: 'admin.config',
        render: function ($el) {
            var $res = $('<div></div>').appendTo($el);
            function load() {
                PI.api.run('admin.config.list', {}, function (rows) {
                    PI.grid($res, { columns: [{ key: 'cfg_key', label: 'Setting' }, { key: 'cfg_value', label: 'Value' }, { key: 'description', label: 'Description' }], rows: rows, footer: false, onRow: function (r) {
                        PI.formDialog({ title: r.cfg_key, width: 460, fields: [{ name: 'cfg_value', label: 'Value', required: true, max: 300, value: r.cfg_value, hint: r.description }],
                            onSave: function (d) { return PI.api.call('admin.config.set', { cfg_key: r.cfg_key, cfg_value: d.cfg_value }); }, done: function () { PI.say('ok', 'Setting saved and audited.'); load(); } });
                    } });
                });
            }
            load();
        }
    };

    PI.screens.lookups = {
        title: 'Lookup lists', group: 'Administration', perm: 'admin.lookups',
        render: function ($el) {
            var $res = $('<div></div>');
            $el.append($('<div class="toolbar"></div>').append($('<button type="button">New entry</button>').button().click(function () { edit(null); }))).append($res);
            function edit(l) {
                l = l || {};
                PI.formDialog({ title: 'Lookup entry', width: 440, fields: [{ name: 'category', label: 'Category', required: true, max: 40, value: l.category, half: true }, { name: 'code', label: 'Code', required: true, max: 40, value: l.code, half: true },
                    { name: 'label', label: 'Label', required: true, max: 100, value: l.label }, { name: 'active', label: 'Active', type: 'checkbox', value: l.code ? l.active : 1 }],
                    onSave: function (d) { return PI.api.call('admin.lookups.save', d); }, done: function () { PI.lookups = {}; PI.say('ok', 'Lookup saved.'); load(); } });
            }
            function load() {
                PI.api.run('admin.lookups.list', {}, function (rows) {
                    PI.grid($res, { columns: [{ key: 'category', label: 'Category' }, { key: 'code', label: 'Code' }, { key: 'label', label: 'Label' }, { key: 'active', label: 'Active', bool: true }], rows: rows, onRow: edit });
                });
            }
            load();
        }
    };

    PI.screens.audit = {
        title: 'Audit log', group: 'Administration', perm: 'admin.audit',
        render: function ($el) {
            var $res = $('<div></div>'), $err = $('<div></div>');
            function search(p) {
                PI.api.run('admin.audit.search', p, function (rows) {
                    PI.grid($res, { columns: [{ key: 'ts', label: 'When' }, { key: 'username', label: 'User' }, { key: 'action', label: 'Action' }, { key: 'entity', label: 'Entity' }, { key: 'entity_id', label: 'Id' },
                        { key: 'outcome', label: 'Outcome', pill: true }, { key: 'detail', label: 'Detail' }, { key: 'correlation', label: 'Correlation' }], rows: rows, limitNote: 200, empty: 'No audit entries match.' });
                });
            }
            $el.append(PI.searchBar([{ name: 'username', label: 'User' }, { name: 'action', label: 'Action' }, { name: 'entity', label: 'Entity' }], search));
            $el.append($res).append('<h3>Application error log</h3>').append($err);
            search({});
            PI.api.run('admin.errors.search', {}, function (rows) {
                PI.grid($err, { columns: [{ key: 'ts', label: 'When' }, { key: 'source', label: 'Source' }, { key: 'user_name', label: 'User' }, { key: 'message', label: 'Message' }, { key: 'correlation', label: 'Correlation' }], rows: rows, empty: 'No application errors recorded.' });
            });
        }
    };
})(jQuery);
