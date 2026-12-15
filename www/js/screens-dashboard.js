/* screens-dashboard.js - KPI dashboard, my tasks, notifications. */
(function ($) {
    function kpi(label, value, alertIf) {
        return $('<div class="kpi"></div>').toggleClass('alert', !!alertIf)
            .append($('<div class="v"></div>').text(value)).append($('<div class="l"></div>').text(label));
    }

    PI.screens.dashboard = {
        title: 'Dashboard', group: 'Home', perm: 'dashboard.view',
        render: function ($el) {
            var $k = $('<div class="kpis"></div>').appendTo($el), $jobs = $('<div></div>'), $tasks = $('<div></div>'), $notes = $('<div></div>');
            PI.api.run('dashboard.summary', {}, function (d) {
                var k = d.kpi;
                $k.append(kpi('Active policies', PI.int(k.active_policies)))
                  .append(kpi('Premium in force', PI.money(k.premium_in_force)))
                  .append(kpi('Open claims', PI.int(k.open_claims)))
                  .append(kpi('Outstanding reserves', PI.money(k.total_reserves)))
                  .append(kpi('Overdue invoices', PI.int(k.overdue_invoices), k.overdue_invoices > 0))
                  .append(kpi('Pending UW referrals', PI.int(k.pending_referrals), k.pending_referrals > 0))
                  .append(kpi('Open SIU claims', PI.int(k.siu_open), k.siu_open > 0))
                  .append(kpi('Expiring in 60 days', PI.int(k.policies_expiring_60)));
                if (d.jobs.length) {
                    $jobs.append('<h3>Latest batch runs</h3>');
                    PI.grid($jobs, { columns: [{ key: 'job', label: 'Job' }, { key: 'started', label: 'Started' }, { key: 'status', label: 'Status', pill: true },
                        { key: 'affected', label: 'Affected', int: true }, { key: 'message', label: 'Result' }], rows: d.jobs, sortable: false, footer: false });
                }
            });
            $el.append($jobs);
            if (PI.can('task.view')) {
                $tasks.append('<h3>My open tasks</h3>');
                $el.append($tasks);
                PI.api.run('tasks.list', { scope: 'mine', status: 'OPEN', limit: 10 }, function (rows) {
                    PI.grid($tasks, { columns: [{ key: 'due_date', label: 'Due' }, { key: 'kind', label: 'Type' }, { key: 'title', label: 'Task' },
                        { key: 'overdue', label: 'Overdue', bool: true }], rows: rows, empty: 'You have no open tasks.', footer: false,
                        onRow: function () { PI.app.open('tasks'); } });
                });
            }
            $notes.append('<h3>Notifications</h3>');
            $el.append($notes);
            PI.api.run('notifications.list', {}, function (rows) {
                PI.grid($notes, { columns: [{ key: 'ts', label: 'When' }, { key: 'subject', label: 'Subject' }, { key: 'body', label: 'Details' }],
                    rows: rows.slice(0, 8), empty: 'No notifications.', footer: false });
            });
        }
    };
})(jQuery);
