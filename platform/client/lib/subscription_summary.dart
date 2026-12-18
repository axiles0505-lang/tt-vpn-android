import 'package:flutter/material.dart';
import 'appearance.dart';
import 'language.dart';
import 'subscription_usage.dart';
import 'traffic_stats.dart';

/// The provider's most recent figures. They say nothing about the live tunnel.
class SubscriptionSummary extends StatelessWidget {
  final SubscriptionUsage usage;
  const SubscriptionSummary(this.usage, {super.key});

  @override
  Widget build(BuildContext context) {
    final used = usage.used;
    final total = usage.total;
    final expiry = usage.expiry?.toLocal();
    final remaining = total != null && total > 0 && used != null
        ? (total - used).clamp(0, total)
        : null;
    final label = remaining != null
        ? tt('Осталось ${formatTraffic(remaining)}',
            '${formatTraffic(remaining)} left')
        : used != null
            ? tt('Использовано ${formatTraffic(used)}',
                '${formatTraffic(used)} used')
            : null;
    final limit = total == null
        ? null
        : total == 0
            ? tt('Без лимита', 'Unlimited')
            : tt('Лимит ${formatTraffic(total)}',
                'Limit ${formatTraffic(total)}');
    final date = expiry?.toString().substring(0, 16);
    final color = remaining != null && remaining * 10 <= total!
        ? Theme.of(context).colorScheme.error
        : Theme.of(context).brightness == Brightness.dark
            ? const Color(0xff56d4b0)
            : const Color(0xff00684f);
    return Padding(
      padding: const EdgeInsets.only(top: 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (label != null || limit != null)
          Wrap(
              alignment: WrapAlignment.spaceBetween,
              spacing: 8,
              runSpacing: 4,
              children: [
                if (label != null)
                  Text(label,
                      style: TextStyle(
                          color: Theme.of(context).colorScheme.onSurface,
                          fontWeight: FontWeight.w700)),
                if (limit != null)
                  Text(limit, style: TextStyle(color: ttMuted(context))),
              ]),
        if (remaining != null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 7),
            child: ExcludeSemantics(
                child: LinearProgressIndicator(
              value: remaining / total!,
              color: color,
              minHeight: 6,
              borderRadius: BorderRadius.circular(4),
              backgroundColor: ttOutline(context),
            )),
          ),
        if (date != null) Text(tt('Срок до $date', 'Expires $date')),
      ]),
    );
  }
}
