package app.haoyu.offline

import android.app.*
import android.content.*
import org.json.JSONObject
import java.time.*
import java.time.temporal.ChronoUnit

class Reminder : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        Store.worker.execute {
            try { runCatching { refresh(context) } }
            finally { pending.finish() }
        }
    }

    companion object {
        private const val CHANNEL = "renewals"
        private const val FLAGS = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        private fun prefs(c: Context) = c.getSharedPreferences("alerts",Context.MODE_PRIVATE)
        private fun manager(c: Context) = c.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        fun allowed(c: Context): Boolean {
            val nm = manager(c)
            nm.createNotificationChannel(NotificationChannel(CHANNEL,"续费提醒", NotificationManager.IMPORTANCE_DEFAULT))
            return nm.areNotificationsEnabled() && nm.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
        }
        fun active(c: Context) = prefs(c).getBoolean("enabled",false) && allowed(c)
        fun enable(c: Context, on: Boolean): Boolean {
            val enabled = on && allowed(c)
            prefs(c).edit().putBoolean("enabled",enabled).apply()
            refresh(c)
            return enabled
        }
        fun time(c: Context, value: String): String {
            if (value.isNotEmpty()) {
                require(value.matches(Regex("(?:[01][0-9]|2[0-3]):[0-5][0-9]")))
                prefs(c).edit().putString("time",value).apply()
                refresh(c)
            }
            return prefs(c).getString("time","09:00")!!
        }
        fun refresh(c: Context): Boolean {
            val alarms = c.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            val tick = PendingIntent.getBroadcast(c,1,Intent(c,Reminder::class.java),FLAGS)
            if (!active(c)) {
                alarms.cancel(tick)
                manager(c).cancel(1)
                return false
            }
            val now = ZonedDateTime.now()
            val today = now.toLocalDate()
            val scheduled = today.atTime(LocalTime.parse(time(c,""))).atZone(now.zone)
            val next = if (scheduled > now) scheduled else scheduled.plusDays(1)
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next.toInstant().toEpochMilli(),tick)
            if (now < scheduled || prefs(c).getString("last","")==today.toString()) return true
            val raw = Store.read(c)
            if (raw.isEmpty()) return true
            val list = JSONObject(raw).getJSONArray("accounts")
            val due = (0 until list.length()).count { index ->
                val a = list.getJSONObject(index)
                val days = a.getInt("remind")
                val date = a.getString("date")
                days >= 0 && date.isNotEmpty() && ChronoUnit.DAYS.between(today,LocalDate.parse(date)) in 0L..days.toLong()
            }
            if (due > 0) {
                val launch = Intent(c,MainActivity::class.java).putExtra("reminders",true)
                val icon = c.resources.getIdentifier("ic_bell","drawable",c.packageName)
                val note = Notification.Builder(c,CHANNEL)
                    .setSmallIcon(icon).setContentTitle("号屿 · 续费提醒")
                    .setContentText("有 " + due + " 个账号临近到期或今天到期，点此查看。")
                    .setVisibility(Notification.VISIBILITY_PRIVATE)
                    .setContentIntent(PendingIntent.getActivity(c,2,launch,FLAGS))
                    .setAutoCancel(true).build()
                manager(c).notify(1,note)
                prefs(c).edit().putString("last",today.toString()).apply()
            }
            return true
        }
    }
}
