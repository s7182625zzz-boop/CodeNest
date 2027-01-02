package cn.mailrelay.pocket;
import android.app.*;
import android.app.job.*;
import android.content.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.util.UUID;

public class Main extends Activity {
    final int blue=0xff1658cc, ink=0xff13294b, gray=0xff516680;
    LinearLayout page;
    String[] channels={"Webhook","Bark","飞书","企业微信","钉钉"};
    boolean busy;
    TextView progress;
    void showHistory(JSONObject a){
        JSONArray log=a.optJSONArray("receipts");
        StringBuilder content=new StringBuilder();
        if(log!=null)for(int i=log.length()-1;i>=0;i--)content.append(log.optString(i)).append("\n\n");
        new AlertDialog.Builder(this).setTitle("最近 30 次处理记录")
            .setMessage(content.length()==0?"还没有处理记录。新邮件到达后，结果会显示在这里。":content.toString().trim())
            .setPositiveButton("完成",null).show();
    }
    int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    LinearLayout column(boolean card){
        LinearLayout v=new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        v.setPadding(dp(18),dp(16),dp(18),dp(16));
        if(card){
            GradientDrawable bg=new GradientDrawable(); bg.setColor(-1); bg.setCornerRadius(dp(20)); v.setBackground(bg);
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(16);page.addView(v,p);
        }
        return v;
    }
    TextView label(LinearLayout v,String s,int size,int color){
        TextView t=new TextView(this);t.setText(s);t.setTextColor(color);t.setTextSize(size);
        t.setPadding(0,dp(5),0,dp(5));if(size>=18)t.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        v.addView(t);return t;
    }
    void button(LinearLayout v,String name,boolean primary,View.OnClickListener click){
        Button b=new Button(this);b.setText(name);b.setTextColor(primary?-1:blue);
        GradientDrawable bg=new GradientDrawable();bg.setColor(primary?blue:0xffeaf1ff);bg.setCornerRadius(dp(14));
        b.setBackground(bg);b.setOnClickListener(click);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(48),v.getOrientation()==0?1:0);
        p.setMargins(dp(2),dp(10),dp(2),0);v.addView(b,p);
    }
    void toast(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
    public void onCreate(Bundle state){
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll=new ScrollView(this);scroll.setBackgroundColor(0xfff1f5fb);
        scroll.setOnApplyWindowInsetsListener((v,i)->{v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;});
        page=column(false);scroll.addView(page);setContentView(scroll);
        try {
            JobScheduler jobs=getSystemService(JobScheduler.class);
        if(jobs.getPendingJob(10)==null && jobs.schedule(new JobInfo.Builder(10,new ComponentName(this,Sync.class))
           .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).setPeriodic(900000).build())==JobScheduler.RESULT_FAILURE)
            toast("后台任务未启用");
        } catch (RuntimeException e) { toast("后台检查不可用，仍可在前台检查"); }
    }
    final Handler handler=new Handler(Looper.getMainLooper());
    final Runnable timer=new Runnable(){public void run(){if(!busy)work(()->Relay.run(Main.this));handler.postDelayed(this,60000);}};
    protected void onResume(){super.onResume();handler.post(timer);}
    protected void onPause(){handler.removeCallbacks(timer);super.onPause();}
    interface Action{void execute() throws Exception;}
    void work(Action action){
        if(busy){toast("正在检查，请稍候");return;} busy=true;
        if(progress==null)progress=label(page,"正在检查…",16,gray);
        else progress.setText("正在检查…");
        Sync.queue.execute(()->{
            try{
                action.execute();JSONArray list=Relay.read(this);
                runOnUiThread(()->{busy=false;if(!isDestroyed())render(list);});
            }catch(Exception ex){runOnUiThread(()->{busy=false;progress.setText("无法读取或保存配置，请解锁设备后重试");});}
        });
    }
    void render(JSONArray list){
        page.removeAllViews();
        label(page,"ANDROID    /    v1.0",13,blue);
        label(page,"多邮箱转发助手",28,ink);
        int enabled=0;
        long delivered=0;
        for(int i=0;i<list.length();i++){
            JSONObject a=list.optJSONObject(i);
            if(a.optBoolean("on",true))enabled++;
            delivered+=a.optLong("sent");
        }
        progress=label(page,enabled+" 个邮箱已启用   ·   累计送达 "+delivered+" 封",16,blue);
        label(page,"前台每分钟检查，后台间隔由系统调度。",14,gray);
        if(list.length()>0)button(page,"立即检查",true,v->work(()->Relay.run(this)));
        button(page,"＋ 添加邮箱",list.length()==0,v->edit(new JSONObject()));
        if(list.length()==0)label(page,"添加邮箱和推送地址后，只转发新到邮件。",15,gray);
        for(int i=0;i<list.length();i++){
            JSONObject a=list.optJSONObject(i);LinearLayout card=column(true);
            label(card,a.optBoolean("on")?"●  已启用   /   "+a.optString("type"):"已暂停",13,blue);
            label(card,a.optString("email"),19,ink);
            label(card,a.optString("status","等待首次检查"),14,a.optString("status").contains("失败")?0xffa02222:gray);
            label(card,(a.optBoolean("includeBody",true)?"含正文摘要":"仅发件人与主题")+(a.optString("filter").isEmpty()?"":"  ·  已设过滤"),14,gray);
            JSONArray q=a.optJSONArray("outbox");
            if(q!=null && q.length()>0){
                int held=0;
                for(int j=0;j<q.length();j++){
                    JSONObject job=q.optJSONObject(j);
                    if(!Relay.compatible(a,job)||job.optInt("tries")>=5)held++;
                }
                label(card,"待发 "+q.length()+" 封 · 已暂停 "+held+" 封",14,0xffa02222);
                button(card,"重试当前地址的任务",false,v->work(()->{
                    Relay.manage(this,a.getString("id"),false);Relay.run(this);
                }));
                if(held>0)button(card,"处理暂停任务",false,v->new android.app.AlertDialog.Builder(this)
                    .setMessage("失败 5 次或目标、正文权限已变化。可恢复原设置后重试。丢弃会永久移除暂停任务。")
                    .setNegativeButton("取消",null).setPositiveButton("丢弃暂停任务",(d,k)->work(()->Relay.manage(this,a.getString("id"),true))).show());
            }
            button(card,"处理记录   ·   已送达 "+a.optLong("sent")+" 封",false,v->showHistory(a));
            LinearLayout row=new LinearLayout(this);card.addView(row);
            button(row,"编辑",false,v->edit(a));
            button(row,"测试推送",false,v->Sync.queue.execute(()->{
                try{Relay.push(a,"多邮箱转发助手","Android v1.0 测试通知");runOnUiThread(()->toast("发送成功"));}
                catch(Exception e){runOnUiThread(()->toast("推送失败，请检查地址与通道")); }
            }));
        }
    }
    EditText field(LinearLayout v,String hint,String s,boolean secret){
        EditText e=new EditText(this);e.setSingleLine();e.setHint(hint);e.setMinHeight(dp(48));e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        e.setInputType(InputType.TYPE_CLASS_TEXT|(secret?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_VARIATION_URI));
        e.setText(s);v.addView(e);return e;
    }
    void update(JSONObject a,boolean remove){
        work(()->{
            JSONArray list=Relay.read(this);
            for(int i=0;i<list.length();i++){
                JSONObject old=list.getJSONObject(i);
                if(!old.optString("id").equals(a.optString("id")))continue;
                if(!remove&&old.getString("email").equals(a.getString("email"))&&old.getString("host").equals(a.getString("host")))
                    a.put("uid",old.optLong("uid")).put("valid",old.optLong("valid")).put("receipts",old.optJSONArray("receipts")).put("sent",old.optLong("sent")).put("outbox",Relay.jobs(old));
                else if(!remove && Relay.jobs(old).length()>0){runOnUiThread(()->toast("有待发任务，请另加邮箱"));return;}
                list.remove(i);break;
            }
            if(!remove) list.put(a);
            Relay.save(this,list);
            if(!remove) Relay.run(this);
        });
    }
    void edit(JSONObject old){
        LinearLayout form=column(false);ScrollView scroll=new ScrollView(this);scroll.addView(form);
        label(form,"收件邮箱 · TLS 993",16,blue);
        EditText email=field(form,"邮箱地址",old.optString("email"),false);
        EditText host=field(form,"IMAP 主机，如 imap.qq.com",old.optString("host"),false);
        EditText pass=field(form,"IMAP 授权码",old.optString("pass"),true);
        label(form,"通知通道",16,blue);
        Spinner type=new Spinner(this);type.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,channels));
        for(int i=0;i<channels.length;i++)if(channels[i].equals(old.optString("type")))type.setSelection(i);
        form.addView(type,-1,dp(52));
        EditText url=field(form,"HTTPS 推送完整地址",old.optString("url"),true);
        label(form,"只转发匹配的邮件",16,blue);
        EditText filter=field(form,"发件人或主题关键词，留空不限",old.optString("filter"),false);
        filter.setInputType(InputType.TYPE_CLASS_TEXT);
        label(form,"多个关键词用逗号分开，命中任意一个即可。",14,gray);
        CheckBox includeBody=new CheckBox(this);includeBody.setText("附带正文摘要");
        includeBody.setChecked(old.optBoolean("includeBody",old.has("id")));form.addView(includeBody);
        CheckBox on=new CheckBox(this);on.setText("启用转发");on.setChecked(old.optBoolean("on",true));form.addView(on);
        label(form,"发件人和主题会发送至所填地址。正文可能含验证码，请仅使用可信通道。",14,gray);
        AlertDialog.Builder b=new AlertDialog.Builder(this).setTitle("邮箱与推送").setView(scroll).setNegativeButton("取消",null).setPositiveButton("保存",null);
        if(old.has("id"))b.setNeutralButton("删除",(d,w)->new AlertDialog.Builder(this).setMessage("删除此邮箱的本机配置和所有待发任务？").setPositiveButton("删除",(x,y)->update(old,true)).setNegativeButton("取消",null).show());
        AlertDialog dialog=b.show();dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dialog.getButton(-1).setOnClickListener(v->{
            String address=email.getText().toString().trim(),server=host.getText().toString().trim(),endpoint=url.getText().toString().trim();
            if(!address.contains("@")||!server.matches("[A-Za-z0-9.-]+")||pass.length()==0||!endpoint.startsWith("https://")||android.net.Uri.parse(endpoint).getHost()==null){toast("请填写邮箱、主机、授权码和 HTTPS 地址");return;}
            if(busy){toast("请稍候再保存");return;}
            try{
                JSONObject a=new JSONObject().put("id",old.optString("id",UUID.randomUUID().toString())).put("email",address).put("host",server)
                  .put("pass",pass.getText().toString()).put("type",type.getSelectedItem()).put("url",endpoint).put("on",on.isChecked()).put("includeBody",includeBody.isChecked()).put("filter",filter.getText().toString().trim());
                dialog.dismiss();update(a,false);
            }catch(Exception e){toast("配置无效");}
        });
    }
}
