package cn.mailrelay.pocket;
import java.io.*;
import java.net.*;
import javax.mail.*;
import com.sun.mail.imap.*;
import javax.mail.internet.*;
import java.util.*;
import org.json.*;
public class Smoke {
    static ByteArrayOutputStream output;
    static String reply;
    static class Mock extends HttpURLConnection {
        Mock(URL u){super(u);output=new ByteArrayOutputStream();}
        public void connect(){}
        public void disconnect(){}
        public boolean usingProxy(){return false;}
        public OutputStream getOutputStream(){return output;}
        public int getResponseCode(){return 200;}
        public InputStream getInputStream(){return new ByteArrayInputStream(reply.getBytes());}
    }
    static class ReversedFolder extends IMAPFolder {
        int requests;
        Message[] messages=new Message[52];
        ReversedFolder(Session session) throws MessagingException {
            super("INBOX",'/',new IMAPSSLStore(session,null),Boolean.TRUE);
            for(int n=0;n<messages.length;n++)messages[n]=new MimeMessage(session);
        }
        public Message[] getMessagesByUID(long first,long end){return messages;}
        public long getUID(Message m){return messages.length-Arrays.asList(messages).indexOf(m);}
        public void fetch(Message[] batch,FetchProfile fp) throws MessagingException {
            requests++;
            if(!fp.contains(FetchProfile.Item.ENVELOPE)||batch.length>20)throw new AssertionError();
            if(requests==2)throw new MessagingException("fallback");
        }
    }
    public static void main(String[] args) throws Exception {
        URL.setURLStreamHandlerFactory(p->p.equals("https")?new URLStreamHandler(){
            protected URLConnection openConnection(URL u){return new Mock(u);}
        }:null);
        if(!Relay.matches("运维， Alert ","Ops","Alert 123")||!Relay.matches("ops","OPS","hi")
            || Relay.matches("通知,发票","demo","营销")||!Relay.matches(" , ","demo","hi"))throw new AssertionError("filter");
        JSONObject a=new JSONObject().put("url","https://invalid.example/test");
        for(String channel:new String[]{"Webhook","Bark","飞书","钉钉","企业微信"}){
            a.put("type",channel);
            reply=channel.equals("Bark")?"{\"code\":200}":"{\"code\":0,\"errcode\":0}";
            Relay.push(a,"主题","测试正文");
            JSONObject body=new JSONObject(output.toString("UTF-8"));
            String message=body.has("msg_type")?body.getJSONObject("content").getString("text"):
                body.has("msgtype")?body.getJSONObject("text").getString("content"):body.getString("body");
            if(!message.contains("测试正文"))throw new AssertionError(channel);
            if(!channel.equals("Webhook")){
                reply="{\"errcode\":400}";
                try{Relay.push(a,"a","b");throw new AssertionError(channel);}catch(IOException expected){}
            }
        }
        try{Relay.push(a.put("url","http://invalid.example"),"a","b");throw new AssertionError();}catch(IOException expected){}
        a.put("type","Bark").put("url","https://invalid.example/old");
        Relay.stage(a,1,"A","body");
        reply="<html>outage</html>";
        if(Relay.attempt(a,0))throw new AssertionError();
        a=new JSONObject(a.toString());
        Relay.stage(a,2,"B","body");
        reply="{\"code\":200}";
        if(!Relay.attempt(a,1)||Relay.jobs(a).length()!=1||a.getLong("uid")!=2)throw new AssertionError();
        a.put("url","https://invalid.example/new");
        if(Relay.attempt(a,0))throw new AssertionError();
        a.put("url","https://invalid.example/old").put("includeBody",false);
        if(Relay.attempt(a,0))throw new AssertionError();
        a.put("includeBody",true);
        if(!Relay.attempt(a,0)||Relay.jobs(a).length()!=0)throw new AssertionError();
        System.out.println("PASS: persistence, failed item isolation, endpoint change, privacy, recovery");
        Session session=Session.getInstance(new Properties());
        ReversedFolder box=new ReversedFolder(session);
        for(int low=1;low<=52;low+=20){
            SortedMap<Long,Message> result=Relay.nextBatch(box,low,53);
            if(result.firstKey()!=low || result.lastKey()!=Math.min(low+19,52))throw new AssertionError("order");
        }
        if(!Relay.nextBatch(box,53,53).isEmpty()||box.requests!=3)throw new AssertionError("batch");
        System.out.println("PASS: 52 reversed UIDs, 3 header batches, fallback, empty inbox");
        MimeMessage msg=new MimeMessage(session);
        msg.setText("测试邮件\n456789","UTF-8");msg.saveChanges();
        java.lang.reflect.Method preview=Relay.class.getDeclaredMethod("preview",Part.class,int.class);
        preview.setAccessible(true);
        if(!"测试邮件 456789".equals(preview.invoke(null,msg,0)))throw new AssertionError();
        System.out.println("PASS: 5 payloads, 4 error responses, HTTP rejection, plain MIME preview");
    }
}
