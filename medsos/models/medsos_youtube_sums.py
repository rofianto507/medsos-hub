from odoo import models
from odoo.orm.models import READ_GROUP_AGGREGATE, parse_read_group_spec
from odoo.tools import SQL

# YouTube API policies: its numbers are not added to those of other platforms, no metric is derived from them.
NO_DERIVED_METRIC_PLATFORMS = ('youtube',)


class MedsosYoutubeSums(models.AbstractModel):
    """Pivot tables, graphs and the groups of a list add the numbers of the records up. The numbers of
    YouTube must not be part of such a sum: the records of YouTube leave out of them, whatever the
    grouping is. Each model names its fields in ``_youtube_summed_fields`` and has a stored
    ``platform_code``."""
    _name = 'medsos.youtube.sums'
    _description = 'Leave YouTube out of sums'

    _youtube_summed_fields = ()

    def _read_group_select(self, aggregate_spec, query):
        if aggregate_spec != '__count':
            fname, property_name, func = parse_read_group_spec(aggregate_spec)
            if fname in self._youtube_summed_fields and not property_name \
                    and func in ('sum', 'avg', 'max', 'min'):
                value = self._field_to_sql(self._table, fname, query)
                platform = self._field_to_sql(self._table, 'platform_code', query)
                return READ_GROUP_AGGREGATE[func](self._table, SQL(
                    'CASE WHEN %s IN %s THEN NULL ELSE %s END',
                    platform, tuple(NO_DERIVED_METRIC_PLATFORMS), value))
        return super()._read_group_select(aggregate_spec, query)
