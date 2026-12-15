/* screens-uw.js - underwriting referrals, rating tables, moratoriums, reinsurance. Uses a jQuery UI accordion. */
(function ($) {
    PI.screens.referrals = {
        title: 'UW referrals', group: 'Underwriting', perm: 'uw.view',
        render: function ($el) {
            var $res = $('<div></div>'), status = 'PENDING';
            var $bar = PI.searchBar([{ name: 'status', label: 'Status', type: 'select', options: ['PENDING', 'APPROVED', 'DECLINED'] }], function (p) { status = p.status || 'PENDING'; load(); }, { status: 'PENDING' });
            $el.append($bar).append($res);
            function load() {
                PI.api.run('uw.referrals', { status: status }, function (rows) {
                    PI.grid($res, { columns: [{ key: 'policy_no', label: 'Quote' }, { key: 'customer', label: 'Insured' }, { key: 'dwelling_limit', label: 'Dwelling limit', money: true }, { key: 'premium', label: 'Premium', money: true },
                        { key: 'reasons', label: 'Reasons' }, { key: 'status', label: 'Status', pill: true }, { key: 'decided_by', label: 'Decided by' }],
                        rows: rows, empty: 'No referrals.', onRow: function (r) {
                            if (r.status !== 'PENDING') { PI.app.open('policy', { id: r.policy_id }); return; }
                            if (!PI.can('uw.decide')) { PI.app.open('policy', { id: r.policy_id }); return; }
                            var $d = PI.formDialog({ title: 'Decide referral ' + r.policy_no, width: 480,
                                fields: [{ name: 'decision', label: 'Decision', type: 'select', options: ['APPROVED', 'DECLINED'], required: true, blank: '' },
                                    { name: 'note', label: 'Underwriting note', type: 'textarea', required: true, max: 500 }],
                                onSave: function (d) { d.referral_id = r.referral_id; return PI.api.call('uw.decide', d); },
                                done: function (res) { PI.say('ok', 'Referral ' + res.decision.toLowerCase() + '.'); load(); } });
                            $d.prepend($('<p></p>').text(r.reasons));
                        } });
                });
            }
            load();
        }
    };

    PI.screens.rates = {
        title: 'Rating tables', group: 'Underwriting', perm: 'uw.view',
        render: function ($el) {
            var $acc = $('<div id="rateAccordion"></div>').appendTo($el);
            PI.api.run('uw.rates.list', {}, function (r) {
                var canEdit = PI.can('uw.rates'), groups = {};
                $.each(r.factors, function (i, f) { (groups[f.factor_type] = groups[f.factor_type] || []).push(f); });
                var $h = $('<h3><a href="#">Base rates per $1,000 (by construction)</a></h3>'), $c = $('<div></div>');
                $acc.append($h).append($c);
                PI.grid($c, { columns: [{ key: 'construction', label: 'Construction' }, { key: 'rate_per_1000', label: 'Rate', num: true }], rows: r.base, sortable: false, footer: false,
                    onRow: canEdit ? function (row) { edit('BASE', null, row.construction, row.rate_per_1000); } : null });
                $.each(groups, function (type, list) {
                    var $hh = $('<h3></h3>').append($('<a href="#"></a>').text('Factor: ' + type)), $cc = $('<div></div>');
                    $acc.append($hh).append($cc);
                    PI.grid($cc, { columns: [{ key: 'factor_key', label: 'Key' }, { key: 'factor', label: 'Factor', num: true }], rows: list, sortable: false, footer: false,
                        onRow: canEdit ? function (row) { edit('FACTOR', type, row.factor_key, row.factor); } : null });
                });
                $acc.accordion({ autoHeight: false, collapsible: true, active: 0 });
                if (!canEdit) { $el.prepend($('<p class="grid-foot"></p>').text('Read only: you do not have permission to change rates.')); }
            });
            function edit(kind, type, key, val) {
                PI.formDialog({ title: 'Edit ' + (type || 'base') + ' ' + key, width: 360, fields: [{ name: 'value', label: 'New value', required: true, value: val }],
                    onSave: function (d) { return PI.api.call('uw.rates.save', { kind: kind, type: type, key: key, value: d.value }); },
                    done: function () { PI.say('ok', 'Rate saved and audited.'); PI.app.open('rates'); } });
            }
        }
    };

    PI.screens.moratoriums = {
        title: 'Moratoriums', group: 'Underwriting', perm: 'uw.view',
        render: function ($el) {
            var $res = $('<div></div>');
            if (PI.can('uw.moratorium')) {
                $el.append($('<div class="toolbar"></div>').append($('<button type="button">New moratorium</button>').button().click(function () { dialog(null); })));
            }
            $el.append($res);
            function dialog(m) {
                m = m || {};
                PI.formDialog({ title: m.id ? 'Edit moratorium' : 'New moratorium', width: 440, fields: [
                    { name: 'state', label: 'State', required: true, max: 2, half: true, value: m.state }, { name: 'active', label: 'Active', type: 'checkbox', value: m.id ? m.active : 1 },
                    { name: 'start_date', label: 'Start date', type: 'date', required: true, half: true, value: m.start_date },
                    { name: 'end_date', label: 'End date', type: 'date', required: true, half: true, value: m.end_date },
                    { name: 'reason', label: 'Reason', required: true, max: 200, value: m.reason }],
                    onSave: function (d) { if (m.id) { d.id = m.id; } return PI.api.call('uw.moratoriums.save', d); },
                    done: function () { PI.say('ok', 'Moratorium saved.'); PI.app.open('moratoriums'); } });
            }
            PI.api.run('uw.moratoriums.list', {}, function (rows) {
                PI.grid($res, { columns: [{ key: 'state', label: 'State' }, { key: 'start_date', label: 'From' }, { key: 'end_date', label: 'To' }, { key: 'reason', label: 'Reason' }, { key: 'active', label: 'Active', bool: true }],
                    rows: rows, empty: 'No moratoriums.', onRow: PI.can('uw.moratorium') ? dialog : null });
            });
        }
    };

    PI.screens.reinsurance = {
        title: 'Reinsurance', group: 'Underwriting', perm: 'uw.view',
        render: function ($el) {
            var $t = $('<div></div>'), $c = $('<div></div>');
            $el.append('<h3>Treaties</h3>').append($t).append('<h3>Latest cessions</h3>').append($c);
            PI.api.run('reins.treaties', {}, function (rows) {
                PI.grid($t, { columns: [{ key: 'name', label: 'Treaty' }, { key: 'reinsurer', label: 'Reinsurer' }, { key: 'cession_pct', label: 'Cession %', num: true }, { key: 'min_tiv', label: 'Min TIV', money: true },
                    { key: 'policies', label: 'Policies', int: true }, { key: 'ceded', label: 'Ceded premium', money: true }], rows: rows, footer: false,
                    onRow: function (r) { PI.api.run('reins.cessions', { treaty_id: r.treaty_id, limit: 50 }, function (cs) { draw(cs); }); } });
            });
            function draw(cs) {
                PI.grid($c, { columns: [{ key: 'policy_no', label: 'Policy' }, { key: 'treaty', label: 'Treaty' }, { key: 'reinsurer', label: 'Reinsurer' }, { key: 'premium_ceded', label: 'Ceded', money: true }], rows: cs, empty: 'No cessions.' });
            }
            PI.api.run('reins.cessions', { limit: 25 }, draw);
        }
    };
})(jQuery);
