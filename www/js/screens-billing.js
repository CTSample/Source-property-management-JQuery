/* screens-billing.js - invoices, payments, refunds, aging, commissions. */
(function ($) {
    PI.payDialog = function (inv, done) {
        PI.formDialog({
            title: 'Post payment to ' + inv.invoice_no, width: 440,
            fields: [
                { name: 'amount', label: 'Amount ($)', type: 'money', required: true, half: true, value: (inv.balance !== undefined ? inv.balance : inv.amount - inv.paid).toFixed(2) },
                { name: 'method', label: 'Method', type: 'select', options: ['CHECK', 'EFT', 'CARD', 'CASH'], required: true, half: true, blank: '' },
                { name: 'reference', label: 'Reference no.', max: 60, hint: 'Required for CHECK and EFT' }],
            saveLabel: 'Post payment',
            onSave: function (d) { d.invoice_id = inv.invoice_id; return PI.api.call('billing.pay', d); },
            done: function (r) { PI.say('ok', 'Payment posted. Balance ' + PI.money(r.balance) + '.'); if (done) { done(r); } }
        });
    };

    PI.screens.invoices = {
        title: 'Invoices', group: 'Billing', perm: 'billing.view',
        render: function ($el) {
            var $res = $('<div></div>');
            function search(p) {
                PI.api.run('billing.invoices', p, function (rows) {
                    PI.grid($res, { columns: [{ key: 'invoice_no', label: 'Invoice' }, { key: 'policy_no', label: 'Policy' }, { key: 'customer', label: 'Insured' }, { key: 'kind', label: 'Type' },
                        { key: 'due_date', label: 'Due' }, { key: 'amount', label: 'Amount', money: true }, { key: 'paid', label: 'Paid', money: true }, { key: 'balance', label: 'Balance', money: true }, { key: 'status', label: 'Status', pill: true }],
                        rows: rows, limitNote: 200, empty: 'No invoices.', onRow: function (r) {
                            if (r.status === 'OPEN' && PI.can('billing.pay')) { PI.payDialog(r, function () { search(p); }); } else { PI.app.open('policy', { id: r.policy_id }); }
                        } });
                });
            }
            $el.append(PI.searchBar([{ name: 'policy_no', label: 'Policy no.' }, { name: 'status', label: 'Status', type: 'select', options: ['OPEN', 'PAID', 'VOID'] },
                { name: 'overdue', label: 'Overdue only (1)', size: 2 }], search));
            $el.append($res);
            search({});
        }
    };

    PI.screens.payments = {
        title: 'Payments', group: 'Billing', perm: 'billing.view',
        render: function ($el) {
            var $res = $('<div></div>').appendTo($el);
            PI.api.run('billing.payments', { limit: 100 }, function (rows) {
                PI.grid($res, { columns: [{ key: 'ts', label: 'Posted' }, { key: 'policy_no', label: 'Policy' }, { key: 'invoice_no', label: 'Invoice' }, { key: 'amount', label: 'Amount', money: true },
                    { key: 'method', label: 'Method' }, { key: 'reference', label: 'Reference' }, { key: 'username', label: 'By' }], rows: rows, empty: 'No payments.' });
            });
        }
    };

    PI.screens.refunds = {
        title: 'Refunds', group: 'Billing', perm: 'billing.view',
        render: function ($el) {
            var $res = $('<div></div>');
            function load(p) {
                PI.api.run('billing.refunds', p || {}, function (rows) {
                    PI.grid($res, { columns: [{ key: 'created', label: 'Requested' }, { key: 'policy_no', label: 'Policy' }, { key: 'amount', label: 'Amount', money: true }, { key: 'reason', label: 'Reason' },
                        { key: 'requested_by', label: 'By' }, { key: 'status', label: 'Status', pill: true }, { key: 'decided_by', label: 'Decided by' }],
                        rows: rows, empty: 'No refunds.', onRow: function (r) {
                            if (!PI.can('billing.refund')) { return; }
                            var opts = r.status === 'PENDING' ? ['APPROVED', 'REJECTED'] : r.status === 'APPROVED' ? ['PAID'] : null;
                            if (!opts) { return; }
                            PI.formDialog({ title: 'Refund ' + PI.money(r.amount), width: 380, fields: [{ name: 'decision', label: 'Decision', type: 'select', options: opts, required: true, blank: '' }],
                                onSave: function (d) { d.refund_id = r.refund_id; return PI.api.call('billing.refundDecide', d); },
                                done: function () { PI.say('ok', 'Refund updated.'); load(p); } });
                        } });
                });
            }
            $el.append(PI.searchBar([{ name: 'status', label: 'Status', type: 'select', options: ['PENDING', 'APPROVED', 'REJECTED', 'PAID'] }], load));
            $el.append($res);
            load();
        }
    };

    PI.screens.aging = {
        title: 'Receivables aging', group: 'Billing', perm: 'billing.view',
        render: function ($el) {
            var $k = $('<div class="kpis"></div>').appendTo($el), $c = $('<div></div>').appendTo($el);
            PI.api.run('billing.aging', {}, function (rows) {
                $.each(rows, function (i, r) { $k.append($('<div class="kpi"></div>').toggleClass('alert', i > 1 && r.balance > 0).append($('<div class="v"></div>').text(PI.money(r.balance))).append($('<div class="l"></div>').text(r.bucket + ' days'))); });
            });
            $c.append('<h3>Agent commissions</h3>');
            var $g = $('<div></div>').appendTo($c);
            PI.api.run('billing.commissions', {}, function (rows) {
                PI.grid($g, { columns: [{ key: 'period', label: 'Period' }, { key: 'agent_code', label: 'Agent' }, { key: 'name', label: 'Name' }, { key: 'policies', label: 'Policies', int: true }, { key: 'base', label: 'Premium base', money: true }, { key: 'amount', label: 'Commission', money: true }], rows: rows });
            });
        }
    };
})(jQuery);
