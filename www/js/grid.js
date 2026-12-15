/* grid.js - a small sortable table helper (the era's "roll your own grid" before data tables were common). */
(function ($) {
    // opts: { columns: [{key,label,num,money,pill,html,render(row)}], rows: [], onRow(row), empty: 'text', footer: true, sortable: true }
    PI.grid = function ($host, opts) {
        var rows = (opts.rows || []).slice(0), sortKey = null, sortDir = 1;
        var cols = opts.columns;

        function cell(col, row) {
            var v = row[col.key];
            if (col.render) { return col.render(row); }
            if (col.money) { return PI.esc(PI.money(v)); }
            if (col.pill) { return PI.pill(v); }
            if (col.int) { return PI.esc(PI.int(v)); }
            if (col.bool) { return v ? 'Yes' : 'No'; }
            return PI.esc(v);
        }

        function draw() {
            $host.empty();
            if (!rows.length) {
                $host.append($('<div class="empty"></div>').text(opts.empty || 'No records found.'));
                return;
            }
            var $t = $('<table class="grid"></table>'), $h = $('<tr></tr>');
            $.each(cols, function (i, c) {
                var $th = $('<th></th>').text(c.label);
                if (c.num || c.money || c.int) { $th.addClass('num'); }
                if (opts.sortable !== false) {
                    $th.addClass('sortable');
                    if (sortKey === c.key) { $th.addClass(sortDir > 0 ? 'sorted-asc' : 'sorted-desc'); }
                    $th.click(function () {
                        if (sortKey === c.key) { sortDir = -sortDir; } else { sortKey = c.key; sortDir = 1; }
                        sortRows(c);
                        draw();
                    });
                }
                $h.append($th);
            });
            $t.append($('<thead></thead>').append($h));
            var $b = $('<tbody></tbody>');
            $.each(rows, function (ri, row) {
                var $tr = $('<tr></tr>');
                $.each(cols, function (i, c) {
                    var $td = $('<td></td>').html(cell(c, row));
                    if (c.num || c.money || c.int) { $td.addClass('num'); }
                    $tr.append($td);
                });
                if (opts.onRow) {
                    $tr.addClass('clickable').click(function (ev) {
                        if ($(ev.target).is('button, a, input')) { return; }
                        opts.onRow(row);
                    });
                }
                $b.append($tr);
            });
            $t.append($b);
            $host.append($t);
            if (opts.footer !== false) {
                $host.append($('<div class="grid-foot"></div>').text(rows.length + (rows.length === 1 ? ' record' : ' records') +
                    (opts.limitNote && rows.length >= opts.limitNote ? ' (result limit reached - refine the search)' : '')));
            }
            if (opts.afterDraw) { opts.afterDraw($host); }
        }

        function sortRows(col) {
            rows.sort(function (a, b) {
                var x = a[col.key], y = b[col.key];
                if (x === null || x === undefined) { x = ''; }
                if (y === null || y === undefined) { y = ''; }
                if (typeof x === 'number' && typeof y === 'number') { return (x - y) * sortDir; }
                x = String(x).toLowerCase();
                y = String(y).toLowerCase();
                return (x < y ? -1 : x > y ? 1 : 0) * sortDir;
            });
        }

        draw();
        return { setRows: function (r) { rows = (r || []).slice(0); draw(); }, getRows: function () { return rows; } };
    };

    // Tabs wrapper: PI.tabs($host, [{id,title,render($panel)}]) builds a jQuery UI tabs widget and lazily renders panels.
    PI.tabs = function ($host, defs, selected) {
        var $ul = $('<ul></ul>'), rendered = {};
        $host.empty().append($ul);
        $.each(defs, function (i, d) {
            var id = 'tab-' + d.id + '-' + new Date().getTime() + i;
            $ul.append($('<li></li>').append($('<a></a>').attr('href', '#' + id).text(d.title)));
            $host.append($('<div></div>').attr('id', id).data('def', d));
        });
        $host.tabs({
            selected: selected || 0,
            show: function (ev, ui) {
                var d = $(ui.panel).data('def');
                if (d && !rendered[d.id]) { rendered[d.id] = true; d.render($(ui.panel)); }
            }
        });
        return $host;
    };
})(jQuery);
