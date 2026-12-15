/* screens-claims.js - claim search, FNOL, claim workbench (status, reserve, payment, notes, subrogation), my queue. */
(function ($) {
    var CAUSES = ['FIRE', 'WIND', 'HAIL', 'WATER', 'THEFT', 'VANDALISM', 'LIGHTNING', 'LIABILITY', 'OTHER'];

    PI.claimDialog = function (policy) {
        PI.formDialog({
            title: 'Report a claim on ' + policy.policy_no,
            fields: [
                { name: 'loss_date', label: 'Date of loss', type: 'date', required: true, half: true },
                { name: 'cause', label: 'Cause of loss', type: 'select', options: CAUSES, required: true, half: true, blank: '' },
                { name: 'description', label: 'What happened?', type: 'textarea', required: true, max: 2000 },
                { name: 'initial_reserve', label: 'Initial reserve ($)', type: 'money', half: true, value: '0.00' }
            ],
            onSave: function (d) { d.policy_id = policy.policy_id; return PI.api.call('claims.create', d); },
            done: function (r) {
                PI.say(r.siu ? 'warn' : 'ok', 'Claim ' + r.claim_no + ' created' + (r.siu ? ' and referred to SIU (fraud score ' + r.fraud_score + ').' : '.'));
                PI.app.open('claim', { id: r.claim_id });
            }
        });
    };

    function showClaim(id) {
        var $host = $('#screen').empty().append('<h2>Claim</h2>');
        var $tools = $('<div class="toolbar"></div>').appendTo($host), $body = $('<div></div>').appendTo($host);
        $tools.append($('<button type="button">Back to search</button>').button().click(function () { PI.app.open('claims'); }));
        PI.api.run('claims.get', { claim_id: id }, function (c) {
            $host.find('h2').html(PI.esc(c.claim_no) + '  ' + PI.pill(c.status) + (c.siu ? ' <span class="pill siu">SIU</span>' : ''));
            function reload(msg) { if (msg) { PI.say('ok', msg); } showClaim(id); }
            function btn(label, perm, show, fn) { if (PI.can(perm) && show) { $tools.append($('<button type="button"></button>').text(label).button().click(fn)); } }

            $.each(c.transitions, function (i, t) {
                btn('Set ' + t, 'claim.edit', true, function () {
                    var needNote = (t === 'DENIED' || t === 'APPROVED' || t === 'REOPENED');
                    PI.formDialog({ title: 'Change status to ' + t, width: 440, fields: [{ name: 'note', label: 'Note', type: 'textarea', required: needNote, max: 500 }],
                        onSave: function (d) { d.claim_id = id; d.status = t; return PI.api.call('claims.setStatus', d); }, done: function () { reload('Status changed to ' + t + '.'); } });
                });
            });
            btn('Assign adjuster', 'claim.edit', true, function () {
                PI.formDialog({ title: 'Assign adjuster', width: 400, fields: [{ name: 'user_id', label: 'Adjuster user id', type: 'int', required: true, min: 1, hint: 'Pick from the list on the Users screen (Adjuster / Claims manager)' }],
                    onSave: function (d) { d.claim_id = id; return PI.api.call('claims.assign', d); }, done: function (r) { reload('Assigned to ' + r.adjuster + '.'); } });
            });
            btn('Change reserve', 'claim.reserve', c.status !== 'CLOSED', function () {
                PI.formDialog({ title: 'Change reserve', width: 440, fields: [
                    { name: 'new_total', label: 'New total reserve ($)', type: 'money', required: true, value: c.reserve.toFixed(2) },
                    { name: 'reason', label: 'Reason', required: true, max: 300 }],
                    onSave: function (d) { d.claim_id = id; return PI.api.call('claims.reserve', d); }, done: function () { reload('Reserve updated.'); } });
            });
            btn('Make payment', 'claim.pay', c.status === 'APPROVED' || c.status === 'SETTLED', function () {
                PI.formDialog({ title: 'Claim payment', width: 460, fields: [
                    { name: 'payee', label: 'Payee', required: true, max: 120, half: true },
                    { name: 'pay_type', label: 'Type', type: 'select', options: ['INDEMNITY', 'EXPENSE', 'ALE'], required: true, half: true, blank: '' },
                    { name: 'amount', label: 'Amount ($)', type: 'money', required: true, half: true },
                    { name: 'note', label: 'Note', max: 300 }],
                    saveLabel: 'Issue payment',
                    onSave: function (d) { d.claim_id = id; return PI.api.call('claims.pay', d); }, done: function () { reload('Payment recorded.'); } });
            });
            btn('Add note', 'claim.edit', true, function () {
                PI.formDialog({ title: 'Add activity', width: 440, fields: [
                    { name: 'kind', label: 'Type', type: 'select', options: ['NOTE', 'CALL', 'INSPECTION', 'EMAIL'], value: 'NOTE', blank: '' },
                    { name: 'note', label: 'Note', type: 'textarea', required: true, max: 1000 }],
                    onSave: function (d) { d.claim_id = id; return PI.api.call('claims.addActivity', d); }, done: function () { reload('Note added.'); } });
            });
            btn('Subrogation', 'claim.subro', c.paid > 0, function () {
                PI.formDialog({ title: 'Open subrogation', width: 440, fields: [
                    { name: 'target', label: 'Responsible party', required: true, max: 120 },
                    { name: 'sought', label: 'Amount sought ($)', type: 'money', required: true }],
                    onSave: function (d) { d.claim_id = id; return PI.api.call('claims.subrogate', d); }, done: function () { reload('Subrogation opened.'); } });
            });

            PI.tabs($body, [
                { id: 'sum', title: 'Summary', render: function ($p) {
                    $p.append(PI.detail([['Policy', p_link(c.policy)], ['Insured', c.customer.first_name + ' ' + c.customer.last_name], ['Loss date', c.loss_date + '  (reported ' + c.reported + ')'],
                        ['Cause', c.cause], ['Description', c.description], ['Adjuster', c.adjuster ? c.adjuster.full_name : 'Unassigned'],
                        ['Reserve', PI.money(c.reserve)], ['Paid', PI.money(c.paid)], ['Recovered', PI.money(c.recovered)],
                        ['Fraud score', c.fraud_score + (c.fraud_note ? ' - ' + c.fraud_note : '')]]));
                    $p.find('a.policy-link').click(function (ev) { ev.preventDefault(); PI.app.open('policy', { id: c.policy.policy_id }); });
                } },
                { id: 'act', title: 'Activity (' + c.activities.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'ts', label: 'When' }, { key: 'username', label: 'User' }, { key: 'kind', label: 'Type' }, { key: 'note', label: 'Note' }], rows: c.activities, sortable: false });
                } },
                { id: 'pay', title: 'Payments (' + c.payments.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'ts', label: 'When' }, { key: 'payee', label: 'Payee' }, { key: 'pay_type', label: 'Type' }, { key: 'amount', label: 'Amount', money: true }, { key: 'username', label: 'By' }], rows: c.payments, empty: 'No payments yet.', sortable: false });
                } },
                { id: 'res', title: 'Reserve history', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'ts', label: 'When' }, { key: 'change', label: 'Change', money: true }, { key: 'new_total', label: 'New total', money: true }, { key: 'reason', label: 'Reason' }, { key: 'username', label: 'By' }], rows: c.reserves, sortable: false });
                } },
                { id: 'sub', title: 'Subrogation (' + c.subrogations.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'target', label: 'Responsible party' }, { key: 'sought', label: 'Sought', money: true }, { key: 'recovered', label: 'Recovered', money: true }, { key: 'status', label: 'Status', pill: true }],
                        rows: c.subrogations, empty: 'No subrogation.', sortable: false, onRow: function (r) {
                            if (!PI.can('claim.subro') || r.status === 'RECOVERED') { return; }
                            PI.formDialog({ title: 'Record recovery', width: 400, fields: [{ name: 'recovered', label: 'Amount recovered ($)', type: 'money', required: true }],
                                onSave: function (d) { d.claim_id = id; d.id = r.id; return PI.api.call('claims.subrogate', d); }, done: function () { reload('Recovery recorded.'); } });
                        } });
                } },
                { id: 'docs', title: 'Documents & letters', render: function ($p) { PI.docsPanel($p, 'CLAIM', id, c.customer.customer_id, c.policy.policy_id); } }
            ]);
        });
    }

    function p_link(p) { return '<a href="#" class="policy-link">' + PI.esc(p.policy_no) + '</a> (' + PI.esc(p.status) + ')'; }

    PI.screens.claims = {
        title: 'Claims', group: 'Claims', perm: 'claim.view',
        render: function ($el) {
            var $res = $('<div></div>');
            function search(p) {
                PI.api.run('claims.search', p, function (rows) {
                    PI.grid($res, { columns: [{ key: 'claim_no', label: 'Claim' }, { key: 'status', label: 'Status', pill: true }, { key: 'policy_no', label: 'Policy' }, { key: 'customer', label: 'Insured' },
                        { key: 'loss_date', label: 'Loss date' }, { key: 'cause', label: 'Cause' }, { key: 'reserve', label: 'Reserve', money: true }, { key: 'paid', label: 'Paid', money: true },
                        { key: 'fraud_score', label: 'Fraud', num: true, render: function (r) { return PI.esc(r.fraud_score) + (r.siu ? ' <span class="pill siu">SIU</span>' : ''); } }],
                        rows: rows, onRow: function (r) { PI.app.open('claim', { id: r.claim_id }); }, limitNote: 200, empty: 'No claims match your search.' });
                });
            }
            $el.append(PI.searchBar([{ name: 'claim_no', label: 'Claim no.' }, { name: 'policy_no', label: 'Policy no.' }, { name: 'customer', label: 'Insured' },
                { name: 'status', label: 'Status', type: 'select', options: ['OPEN', 'INVESTIGATING', 'APPROVED', 'DENIED', 'SETTLED', 'CLOSED', 'REOPENED'] },
                { name: 'cause', label: 'Cause', type: 'select', options: CAUSES }], search));
            $el.append($res);
            search({});
        }
    };

    PI.screens.claim = { title: 'Claim', group: 'Claims', perm: 'claim.view', hidden: true, render: function ($el, a) { showClaim(a.id); } };

    PI.screens.myclaims = {
        title: 'My claim queue', group: 'Claims', perm: 'claim.edit',
        render: function ($el) {
            var $res = $('<div></div>').appendTo($el);
            PI.api.run('claims.myQueue', {}, function (rows) {
                PI.grid($res, { columns: [{ key: 'claim_no', label: 'Claim' }, { key: 'status', label: 'Status', pill: true }, { key: 'loss_date', label: 'Loss date' }, { key: 'cause', label: 'Cause' }, { key: 'reserve', label: 'Reserve', money: true }],
                    rows: rows, empty: 'No claims are assigned to you.', onRow: function (r) { PI.app.open('claim', { id: r.claim_id }); } });
            });
        }
    };
})(jQuery);
