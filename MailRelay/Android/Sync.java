package cn.mailrelay.pocket;
import android.app.job.*;
import java.util.concurrent.*;
public class Sync extends JobService {
    static final ExecutorService queue=Executors.newSingleThreadExecutor();
    Future<?> task;
    public boolean onStartJob(JobParameters p){
        task=queue.submit(()->{
            try{ Relay.run(this); }catch(Exception ignored){}
            if(!Thread.currentThread().isInterrupted()) jobFinished(p,false);
        });
        return true;
    }
    public boolean onStopJob(JobParameters p){
        if(task!=null) task.cancel(true);
        return true;
    }
}
