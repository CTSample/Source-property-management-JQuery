/* screens-reports.js - report picker, on-screen grid and CSV export. */
(function ($) {
    function label(k) { return k.replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); }); }
    var MONEY = /premium|amount|reserve|paid|base|limit|ceded|balance/;

    PI.screens.reports = {
        title: 'Reports', group: 'Reports', perm: 'report.view',
        render: function ($el) {
            var $res = $('<div></div>'), $bar = $('<form class="search-form"></form>'), $sel = $('<select id="reportKey"></select>'), cur = null;
            $bar.append('<label for="reportKey">Report:</label>').append($sel);
            $bar.append($('<input type="text" name="from" size="10" placeholder="From date" />').datepicker({ dateFormat: 'yy-mm-dd' }));
            $bar.append($('<input type="text" name="to" size="10" placeholder="To date" />').datepicker({ dateFormat: 'yy-mm-dd' }));
            $bar.append($('<button type="submit">Run</button>').button());
            $bar.append($('<button type="button" id="csvBtn">Export CSV</button>').button().click(function () {
                var p = params();
                PI.api.run('reports.csv', p, function (r) { PI.download(r.filename, r.csv, 'text/csv'); PI.say('ok', r.count + ' rows exported to ' + r.filename + '.'); });
            }));
            $el.append($bar).append($res);
            function params() { var p = {}; $.each(PI.formData($bar), function (k, v) { if (v !== '' && k !== 'x') { p[k] = v; } }); p.report = $sel.val(); return p; }
            $bar.submit(function (ev) {
                ev.preventDefault();
                PI.api.run('reports.run', params(), function (r) {
                    var cols = $.map(r.columns, function (k) { return { key: k, label: label(k), money: MONEY.test(k) && k !== 'policies' }; });
                    $res.empty().append($('<h3></h3>').text(r.title + ' (' + r.count + ' rows)'));
                    var $g = $('<div></div>').appendTo($res);
                    PI.grid($g, { columns: cols, rows: r.rows, empty: 'The report returned no rows.' });
                });
            });
            PI.api.run('reports.list', {}, function (list) {
                $.each(list, function (i, r) { $sel.append($('<option></option>').val(r.key).text(r.title)); });
                $bar.submit();
            });
        }
    };
})(jQuery);
