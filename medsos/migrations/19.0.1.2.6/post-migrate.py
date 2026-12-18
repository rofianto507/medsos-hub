"""The media no longer has a "Public URL": every media needs an uploaded file. Media that only had a URL
cannot be sent any more: list them in the log so they can be replaced by an upload."""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT m.id, m.name FROM medsos_media m
         WHERE NOT EXISTS (SELECT 1 FROM ir_attachment a
                            WHERE a.res_model = 'medsos.media' AND a.res_id = m.id AND a.res_field = 'file')
    """)
    rows = cr.fetchall()
    if rows:
        _logger.warning('Medsos: %d media have no uploaded file (they only had a public URL) and cannot '
                        'be sent: upload a file for them: %s', len(rows),
                        ', '.join('%s (id %s)' % (name, id_) for id_, name in rows))
