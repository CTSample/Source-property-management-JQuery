/* screens-policies.js - policy search, policy view, quote/rate, endorse, cancel, reinstate, renew, bind. */
(function ($) {
    var DEDUCTIBLES = ['500', '1000', '2500', '5000'], LIABILITY = ['100000', '300000', '500000'];

    // ---- quote dialog: rating is done on the server; the dialog just shows the worksheet ----
    PI.quoteDialog = function (customer, policyDefaults) {
        var props = $.map(customer.properties, function (p) { return { value: p.property_id, label: p.address + ', ' + p.city + ' (' + PI.money(p.dwelling_value) + ')' }; });
        var fields = [
            { name: 'property_id', label: 'Property', type: 'select', options: props, required: true, blank: '' },
            { name: 'effective', label: 'Effective date', type: 'date', required: true, half: true, value: PI.addDays(PI.today(), 1) },
            { name: 'term_months', label: 'Term', type: 'select', options: [{ value: 12, label: '12 months' }, { value: 6, label: '6 months' }], half: true, value: 12, blank: '' },
            { name: 'dwelling_limit', label: 'Dwelling limit ($)', type: 'int', required: true, half: true, min: 20000 },
            { name: 'contents_limit', label: 'Contents limit ($)', type: 'int', half: true, min: 0 },
            { name: 'liability_limit', label: 'Liability limit', type: 'select', options: LIABILITY, half: true, value: '300000', blank: '' },
            { name: 'deductible', label: 'Deductible', type: 'select', options: DEDUCTIBLES, half: true, value: '1000', blank: '' }
        ];
        var $f = PI.buildForm(fields), $ws = $('<div id="rateWorksheet"></div>'), $wrap = $('<div></div>').append($f).append($ws), $d, rated = false;
        $f.find('[name="property_id"]').change(function () {
            var pr = null, id = $(this).val();
            $.each(customer.properties, function (i, p) { if (String(p.property_id) === id) { pr = p; } });
            if (pr) { $f.find('[name="dwelling_limit"]').val(pr.dwelling_value); $f.find('[name="contents_limit"]').val(Math.floor(pr.dwelling_value / 2)); }
        });
        function params() { var d = PI.validateForm($f); return d; }
        function showRate() {
            var d = params();
            if (!d) { return; }
            $ws.empty();
            PI.api.call('policies.rate', d).done(function (r) {
                rated = true;
                $ws.append('<h3>Rating worksheet</h3>');
                var $t = $('<table class="worksheet"></table>');
                $t.append('<tr><td>Base rate per $1,000</td><td class="mono">' + PI.esc(r.worksheet.base_rate_per_1000) + '</td></tr>');
                $.each(r.worksheet.factors, function (i, f) { $t.append($('<tr></tr>').append($('<td></td>').text(f.label)).append($('<td class="mono"></td>').text(f.factor.toFixed(2)))); });
                $t.append($('<tr></tr>').append('<td><b>Combined factor</b></td>').append($('<td class="mono"></td>').text(r.worksheet.combined_factor)));
                $ws.append($t);
                PI.grid($ws, { columns: [{ key: 'label', label: 'Coverage' }, { key: 'cov_limit', label: 'Limit', money: true }, { key: 'premium', label: 'Premium', money: true }], rows: r.coverages, sortable: false, footer: false });
                $ws.append($('<p></p>').html('<b>Premium ' + PI.esc(PI.money(r.premium)) + '</b> + policy fee ' + PI.esc(PI.money(r.fee)) + ' = <b>' + PI.esc(PI.money(r.total)) + '</b>'));
                if (r.moratorium) { $ws.append($('<div class="banner error"></div>').text('New business is suspended: ' + r.moratorium)); }
                if (r.referral_reasons.length) { $ws.append($('<div class="banner warn"></div>').text('This risk will be referred to underwriting: ' + r.referral_reasons.join('; '))); }
            }).fail(function (e) { PI.formError($f, e); });
        }
        var b = {};
        b['Calculate premium'] = showRate;
        b['Save quote'] = function () {
            var d = params();
            if (!d) { return; }
            PI.api.call('policies.quote', d).done(function (r) {
                $d.dialog('close');
                PI.say('ok', 'Quote ' + r.policy_no + ' saved' + (r.status === 'REFERRED' ? ' and referred to underwriting.' : '.'));
                PI.app.open('policy', { id: r.policy_id });
            }).fail(function (e) { PI.formError($f, e); });
        };
        b['Cancel'] = function () { $(this).dialog('close'); };
        $d = PI.dialog({ title: 'New quote for ' + customer.first_name + ' ' + customer.last_name, width: 620, content: $wrap, buttons: b });
        if (customer.properties.length === 1) { $f.find('[name="property_id"]').val(customer.properties[0].property_id).change(); }
    };

    function actionDialog(title, fields, call, pid, doneMsg) {
        PI.formDialog({ title: title, fields: fields, onSave: function (d) { d.policy_id = pid; return PI.api.call(call, d); },
            done: function () { PI.say('ok', doneMsg); showPolicy(pid); } });
    }

    function showPolicy(id) {
        var $host = $('#screen').empty().append('<h2>Policy</h2>');
        var $tools = $('<div class="toolbar"></div>').appendTo($host), $body = $('<div></div>').appendTo($host);
        $tools.append($('<button type="button">Back to search</button>').button().click(function () { PI.app.open('policies'); }));
        PI.api.run('policies.get', { policy_id: id }, function (p) {
            $host.find('h2').html(PI.esc(p.policy_no) + '  ' + PI.pill(p.status));
            var st = p.status;
            function btn(label, perm, show, fn) {
                if (PI.can(perm) && show) { $tools.append($('<button type="button"></button>').text(label).button().click(fn)); }
            }
            btn('Bind policy', 'policy.bind', st === 'QUOTE', function () {
                PI.confirm('Bind policy', 'Bind ' + p.policy_no + ' and generate the premium invoice?', function () {
                    PI.api.run('policies.bind', { policy_id: id }, function (r) { PI.say('ok', 'Policy bound. Invoice ' + r.invoice_no + ' created.'); showPolicy(id); });
                }, 'Bind');
            });
            btn('Endorse', 'policy.endorse', st === 'ACTIVE', function () {
                actionDialog('Endorse ' + p.policy_no, [
                    { name: 'effective', label: 'Endorsement effective date', type: 'date', required: true, value: PI.today() },
                    { name: 'dwelling_limit', label: 'Dwelling limit ($)', type: 'int', required: true, value: p.dwelling_limit, half: true, min: 20000 },
                    { name: 'contents_limit', label: 'Contents limit ($)', type: 'int', required: true, value: p.contents_limit, half: true, min: 0 },
                    { name: 'liability_limit', label: 'Liability limit', type: 'select', options: LIABILITY, value: String(p.liability_limit), half: true, blank: '' },
                    { name: 'deductible', label: 'Deductible', type: 'select', options: DEDUCTIBLES, value: String(p.deductible), half: true, blank: '' }
                ], 'policies.endorse', id, 'Endorsement applied.');
            });
            btn('Cancel policy', 'policy.cancel', st === 'ACTIVE', function () {
                actionDialog('Cancel ' + p.policy_no, [
                    { name: 'cancel_date', label: 'Cancellation date', type: 'date', required: true, value: PI.today() },
                    { name: 'reason', label: 'Reason', type: 'select', options: PI.lookup('CANCEL_REASON').length ? $.map(PI.lookup('CANCEL_REASON'), function (x) { return { value: x.code, label: x.label }; }) : ['INSURED_REQUEST', 'NON_PAYMENT', 'UNDERWRITING', 'FRAUD', 'SOLD_PROPERTY'], required: true, blank: '' }
                ], 'policies.cancel', id, 'Policy cancelled.');
            });
            btn('Reinstate', 'policy.reinstate', st === 'CANCELLED', function () {
                PI.confirm('Reinstate policy', 'Reinstate ' + p.policy_no + '? Cancelled-for-fraud policies and those past the window cannot be reinstated.', function () {
                    PI.api.run('policies.reinstate', { policy_id: id }, function () { PI.say('ok', 'Policy reinstated.'); showPolicy(id); });
                }, 'Reinstate');
            });
            btn('Create renewal', 'policy.renew', st === 'ACTIVE', function () {
                PI.api.run('policies.renew', { policy_id: id }, function (r) { PI.say('ok', 'Renewal quote ' + r.policy_no + ' created.'); PI.app.open('policy', { id: r.policy_id }); });
            });
            btn('Payment plan', 'billing.plan', st === 'ACTIVE', function () {
                actionDialog('Payment plan for ' + p.policy_no, [
                    { name: 'installments', label: 'Installments (2-12)', type: 'int', required: true, value: 4, half: true, min: 2, maxValue: 12 },
                    { name: 'down_pct', label: 'Down payment %', type: 'int', required: true, value: 25, half: true, min: 10, maxValue: 100 },
                    { name: 'autopay', label: 'Automatic payments', type: 'checkbox' }
                ], 'billing.plan.create', id, 'Payment plan created.');
            });
            btn('Report a claim', 'claim.create', st === 'ACTIVE' || st === 'CANCELLED' || st === 'EXPIRED', function () { PI.claimDialog(p); });

            PI.tabs($body, [
                { id: 'sum', title: 'Summary', render: function ($p) {
                    $p.append(PI.detail([
                        ['Insured', p.customer.first_name + ' ' + p.customer.last_name + ' (' + p.customer.customer_no + ')'],
                        ['Property', p.property.address + ', ' + p.property.city + ', ' + p.property.state + ' ' + p.property.zip],
                        ['Term', p.effective + ' to ' + p.expiration], ['Agent', p.agent ? p.agent.name : ''],
                        ['Premium', PI.money(p.premium) + ' + fee ' + PI.money(p.fee)], ['Deductible', PI.money(p.deductible)],
                        ['Cancellation', p.cancel_date ? p.cancel_date + ' (' + p.cancel_reason + ')' : ''] ]));
                    if (p.referral) { $p.append($('<div class="banner warn"></div>').text('Referral ' + p.referral.status + ': ' + p.referral.reasons + (p.referral.note ? ' - ' + p.referral.note : ''))); }
                    $p.append('<h3>Coverages</h3>');
                    PI.grid($p.append('<div></div>').children().last(), { columns: [{ key: 'label', label: 'Coverage' }, { key: 'cov_limit', label: 'Limit', money: true }, { key: 'premium', label: 'Premium', money: true }], rows: p.coverages, sortable: false, footer: false });
                    if (p.cessions.length) {
                        $p.append('<h3>Reinsurance cessions</h3>');
                        PI.grid($p.append('<div></div>').children().last(), { columns: [{ key: 'name', label: 'Treaty' }, { key: 'reinsurer', label: 'Reinsurer' }, { key: 'premium_ceded', label: 'Ceded premium', money: true }], rows: p.cessions, sortable: false, footer: false });
                    }
                } },
                { id: 'hist', title: 'History', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'ts', label: 'When' }, { key: 'username', label: 'User' }, { key: 'action', label: 'Action' }, { key: 'detail', label: 'Detail' }, { key: 'premium_delta', label: 'Premium change', money: true }], rows: p.history, sortable: false });
                } },
                { id: 'bill', title: 'Billing (' + p.invoices.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'invoice_no', label: 'Invoice' }, { key: 'kind', label: 'Type' }, { key: 'due_date', label: 'Due' }, { key: 'amount', label: 'Amount', money: true }, { key: 'paid', label: 'Paid', money: true }, { key: 'status', label: 'Status', pill: true }],
                        rows: p.invoices, empty: 'No invoices.', onRow: function (r) { if (r.status === 'OPEN' && PI.can('billing.pay')) { PI.payDialog(r, function () { showPolicy(id); }); } } });
                } },
                { id: 'clm', title: 'Claims (' + p.claims.length + ')', render: function ($p) {
                    PI.grid($p, { columns: [{ key: 'claim_no', label: 'Claim' }, { key: 'status', label: 'Status', pill: true }, { key: 'loss_date', label: 'Loss date' }, { key: 'cause', label: 'Cause' }, { key: 'reserve', label: 'Reserve', money: true }, { key: 'paid', label: 'Paid', money: true }],
                        rows: p.claims, empty: 'No claims on this policy.', onRow: function (r) { PI.app.open('claim', { id: r.claim_id }); } });
                } },
                { id: 'docs', title: 'Documents & letters', render: function ($p) { PI.docsPanel($p, 'POLICY', id, p.customer_id); } }
            ]);
        });
    }

    PI.screens.policies = {
        title: 'Policies', group: 'Policy Admin', perm: 'policy.view',
        render: function ($el) {
            var $res = $('<div></div>');
            function search(p) {
                PI.api.run('policies.search', p, function (rows) {
                    PI.grid($res, { columns: [{ key: 'policy_no', label: 'Policy' }, { key: 'status', label: 'Status', pill: true }, { key: 'customer', label: 'Insured' }, { key: 'property', label: 'Property' },
                        { key: 'effective', label: 'Effective' }, { key: 'expiration', label: 'Expires' }, { key: 'premium', label: 'Premium', money: true }],
                        rows: rows, onRow: function (r) { PI.app.open('policy', { id: r.policy_id }); }, limitNote: 200, empty: 'No policies match your search.' });
                });
            }
            $el.append(PI.searchBar([{ name: 'policy_no', label: 'Policy no.' }, { name: 'customer', label: 'Insured' },
                { name: 'status', label: 'Status', type: 'select', options: ['QUOTE', 'REFERRED', 'DECLINED', 'ACTIVE', 'CANCELLED', 'EXPIRED', 'NONRENEWED'] },
                { name: 'expiring_before', label: 'Expiring by', type: 'date' }], search));
            $el.append($res);
            search({});
        }
    };

    PI.screens.policy = { title: 'Policy', group: 'Policy Admin', perm: 'policy.view', hidden: true, render: function ($el, a) { showPolicy(a.id); } };
})(jQuery);
