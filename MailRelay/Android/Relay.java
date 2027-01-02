package cn.mailrelay.pocket;

import android.content.*;
import android.security.keystore.*;
import android.util.Base64;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.*;
import javax.mail.*;
import com.sun.mail.imap.*;
import org.json.*;

final class Relay {
    private static final String KEY = "relay.accounts";
    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("pocket",0);
    }
    private static SecretKey key() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if(ks.containsAlias(KEY)) return (SecretKey)ks.getKey(KEY,null);
        KeyGenerator gen = KeyGenerator.getInstance("AES","AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(KEY,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());
        return gen.generateKey();
    }
    static synchronized JSONArray read(Context c) throws Exception {
        String data = prefs(c).getString(KEY,null);
        if(data==null) return new JSONArray();
        String[] pair=data.split(":");
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(pair[0],2)));
        return new JSONArray(new String(aes.doFinal(Base64.decode(pair[1],2)),StandardCharsets.UTF_8));
    }
    static synchronized void save(Context c,JSONArray list) throws Exception {
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.ENCRYPT_MODE,key());
        byte[] encrypted=aes.doFinal(list.toString().getBytes(StandardCharsets.UTF_8));
        if(!prefs(c).edit().putString(KEY,Base64.encodeToString(aes.getIV(),2)+":"+Base64.encodeToString(encrypted,2)).commit())
            throw new IOException();
    }
    static void push(JSONObject a,String title,String body) throws Exception {
        URL url=new URL(a.getString("url"));
        if(!url.getProtocol().equals("https")) throw new IOException();
        String channel=a.getString("type");
        JSONObject payload=new JSONObject();
        if(channel.equals("飞书")||channel.equals("企业微信")||channel.equals("钉钉")){
            boolean fs=channel.equals("飞书");
            payload.put(fs?"msg_type":"msgtype","text").put(fs?"content":"text",
                new JSONObject().put(fs?"text":"content",title+"\n"+body));
        }else payload.put("title",title).put("body",body);
        HttpURLConnection h=(HttpURLConnection)url.openConnection();
        try {
            h.setConnectTimeout(10000); h.setReadTimeout(10000);
            h.setInstanceFollowRedirects(false);
            h.setRequestMethod("POST"); h.setDoOutput(true);
            h.setRequestProperty("Content-Type","application/json; charset=utf-8");
            try(OutputStream os=h.getOutputStream()){os.write(payload.toString().getBytes(StandardCharsets.UTF_8));}
            if(h.getResponseCode()/100!=2) throw new IOException();
            if(!channel.equals("Webhook")){
                StringBuilder b=new StringBuilder();
                try(Reader r=new InputStreamReader(h.getInputStream(),StandardCharsets.UTF_8)){
                    for(int ch;(ch=r.read())!=-1 && b.length()<32768;) b.append((char)ch);
                }
                JSONObject reply=new JSONObject(b.toString());
                String key=channel.equals("Bark")?"code":channel.equals("飞书")?
                    (reply.has("code")?"code":"StatusCode"):"errcode";
                Object code=reply.opt(key);
                if(!(code instanceof Integer || code instanceof Long) ||
                    ((Number)code).longValue()!=(channel.equals("Bark")?200:0)) throw new IOException();
                if(channel.equals("飞书") && reply.has("StatusCode") && reply.optInt("StatusCode",-1)!=0)
                    throw new IOException();
            }
        }finally{h.disconnect();}
    }
    private static String preview(Part p,int depth) throws Exception {
        if(depth>5||Part.ATTACHMENT.equalsIgnoreCase(p.getDisposition())) return "";
        if(p.isMimeType("text/plain")||p.isMimeType("text/html")){
            String s=String.valueOf(p.getContent());
            if(p.isMimeType("text/html")) s=android.text.Html.fromHtml(s,0).toString();
            s=s.trim().replaceAll("\\s+"," ");
            return s.substring(0,Math.min(500,s.length()));
        }
        if(p.isMimeType("multipart/*")){
            Multipart m=(Multipart)p.getContent();
            for(int i=0;i<m.getCount();i++){
                String t=preview(m.getBodyPart(i),depth+1);
                if(!t.isEmpty()) return t;
            }
        }
        return "";
    }
    static boolean matches(String filter,String sender,String title) {
        String text=(sender+" "+title).toLowerCase(Locale.ROOT);
        boolean specified=false;
        for(String part:filter.split("[,，]")){
            String word=part.trim().toLowerCase(Locale.ROOT);
            if(word.isEmpty())continue;
            specified=true;
            if(text.contains(word))return true;
        }
        return !specified;
    }
    static void receipt(JSONObject a,long id,String status) throws Exception {
        JSONArray log=a.optJSONArray("receipts");
        if(log==null)log=new JSONArray();
        log.put(new java.text.SimpleDateFormat("MM-dd HH:mm",Locale.ROOT).format(new Date())+"   "+status+"   #"+id);
        while(log.length()>30)log.remove(0);
        a.put("receipts",log);
    }
    static SortedMap<Long,Message> nextBatch(IMAPFolder folder, long first, long next) throws MessagingException {
        TreeMap<Long,Message> ordered=new TreeMap<>();
        if(first>=next)return ordered;
        for(Message msg:folder.getMessagesByUID(first,next-1)){
            if(msg==null||msg.isExpunged())continue;
            long uid=folder.getUID(msg);
            if(uid<=0)throw new MessagingException("Missing UID");
            if(uid<first||uid>=next)continue;
            ordered.put(uid,msg);
            if(ordered.size()>20)ordered.pollLastEntry();
        }
        if(ordered.size()>1){
            FetchProfile headers=new FetchProfile();
            headers.add(FetchProfile.Item.ENVELOPE);
            try{
                folder.fetch(ordered.values().toArray(new Message[0]),headers);
            }catch(FolderClosedException ex){
                throw ex;
            }catch(MessagingException unsupported){
                // The provider may reject bulk FETCH. JavaMail will fetch missing headers lazily.
            }
        }
        return ordered;
    }
    static JSONArray jobs(JSONObject a) throws JSONException {
        if(!a.has("outbox")) a.put("outbox",new JSONArray());
        return a.getJSONArray("outbox");
    }
    static boolean compatible(JSONObject a,JSONObject job) {
        return a.optString("url").equals(job.optString("url")) &&
            a.optString("type").equals(job.optString("type")) &&
            (!job.optBoolean("includesBody",true) || a.optBoolean("includeBody",true));
    }
    static void stage(JSONObject a,long id,String title,String body) throws JSONException {
        jobs(a).put(new JSONObject().put("uid",id).put("title",title).put("body",body)
            .put("url",a.getString("url")).put("type",a.getString("type"))
            .put("includesBody",a.optBoolean("includeBody",true)));
        a.put("uid",id);
    }
    static boolean attempt(JSONObject a,int index) throws Exception {
        JSONArray q=jobs(a);
        JSONObject job=q.getJSONObject(index);
        long id=job.getLong("uid");
        if(!compatible(a,job)) return false;
        try {push(a,job.getString("title"),job.getString("body"));}
        catch(Exception e){
            int tries=job.optInt("tries")+1;
            job.put("tries",tries).put("after",System.currentTimeMillis()+60000L*(1L<<Math.min(tries-1,6)));
            receipt(a,id,tries>=5?"失败已暂停":"失败待重试");
            return false;
        }
        q.remove(index);
        receipt(a,id,"通道已接收");
        a.put("sent",a.optLong("sent")+1);
        return true;
    }
    static void retry(Context c,JSONArray list,JSONObject a) throws Exception {
        JSONArray q=jobs(a);
        int left=3;
        for(int i=0;i<q.length() && left>0;){
            if(Thread.currentThread().isInterrupted())throw new InterruptedException();
            JSONObject j=q.getJSONObject(i);
            if(!compatible(a,j)||j.optInt("tries")>=5||j.optLong("after")>System.currentTimeMillis()){i++;continue;}
            if(!attempt(a,i))i++;
            save(c,list);
            left--;
        }
    }
    static synchronized void manage(Context c,String account,boolean discard) throws Exception {
        JSONArray list=read(c);
        for(int i=0;i<list.length();i++){
            JSONObject a=list.getJSONObject(i);
            if(!account.equals(a.optString("id")))continue;
            JSONArray q=jobs(a);
            for(int j=q.length()-1;j>=0;j--){
                JSONObject task=q.getJSONObject(j);
                if(discard){
                    if(!compatible(a,task)||task.optInt("tries")>=5)q.remove(j);
                }else if(compatible(a,task))task.put("tries",0).put("after",0);
            }
            save(c,list);
            break;
        }
    }
    private static String check(Context c,JSONArray list,JSONObject a) throws Exception {
        Properties props=new Properties();
        for(String k:new String[]{"connectiontimeout","timeout","writetimeout"}) props.setProperty("mail.imaps."+k,"12000");
        props.setProperty("mail.imaps.ssl.checkserveridentity","true");
        props.setProperty("mail.imaps.peek","true");
        Session session=Session.getInstance(props);
        try(IMAPStore store=new IMAPSSLStore(session,null)){
            store.connect(a.getString("host"),993,a.getString("email"),a.getString("pass"));
            if(store.hasCapability("ID")) store.id(Collections.singletonMap("name","MailRelay"));
            IMAPFolder folder=(IMAPFolder)store.getFolder("INBOX");
            folder.open(Folder.READ_ONLY);
            long validity=folder.getUIDValidity(), next=folder.getUIDNext();
            if(validity<=0||next<=0) throw new MessagingException();
            if(a.optLong("valid")!=validity){
                if(a.optLong("valid")>0)receipt(a,next-1,"邮箱序号已重置，请核对收件箱");
                a.put("valid",validity).put("uid",next-1);
                save(c,list); return "已连接，开始监听新邮件";
            }
            long first=a.getLong("uid")+1;
            int count=0, skipped=0;
            long end=Math.min(next,first+512);
            SortedMap<Long,Message> batch=nextBatch(folder,first,end);
            if(batch.isEmpty()&&first<end){a.put("uid",end-1);save(c,list);}
            for(Map.Entry<Long,Message> entry:batch.entrySet()){
                if(jobs(a).length()>=100)return "待发已满，请处理暂停任务";
                if(Thread.currentThread().isInterrupted()) throw new InterruptedException();
                Message msg=entry.getValue();
                long id=entry.getKey();
                if(msg.isExpunged()) continue;
                Address[] from=msg.getFrom();
                String sender=from==null||from.length==0?"未知发件人":from[0].toString();
                String title=Objects.toString(msg.getSubject(),"无主题");
                if(matches(a.optString("filter"),sender,title)){
                    String body=sender;
                    if(a.optBoolean("includeBody",true)) {
                        int size=msg.getSize();
                        body+="\n"+(size>=0&&size<1048576?preview(msg,0):"大邮件，仅转发摘要");
                    }
                    stage(a,id,title,body);
                    save(c,list);
                    if(attempt(a,jobs(a).length()-1))count++;
                }else{
                    receipt(a,id,"已过滤");
                    skipped++;
                }
                a.put("uid",id); save(c,list);
            }
            return "已转发 "+count+" 封 · 已过滤 "+skipped+" 封";
        }
    }
    static synchronized void run(Context c) throws Exception {
        JSONArray list=read(c);
        for(int i=0;i<list.length()&&!Thread.currentThread().isInterrupted();i++){
            JSONObject a=list.getJSONObject(i);
            if(!a.optBoolean("on",true)) continue;
            String result;
            try{retry(c,list,a);result=check(c,list,a);}
            catch(InterruptedException e){Thread.currentThread().interrupt();return;}
            catch(AuthenticationFailedException e){result="登录失败，请检查授权码";}
            catch(Exception e){result="检查失败，请核对网络和 IMAP 设置";}
            a.put("status",new java.text.SimpleDateFormat("MM-dd HH:mm",Locale.ROOT).format(new Date())+"  "+result);
            save(c,list);
        }
    }
}
