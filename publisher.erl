-module(publisher).
-export([start/0, send/2]).

-define(URL, "http://127.0.0.1:8000/results").

start() ->
    {ok, _} = application:ensure_all_started(inets),
    ok.

%% Runs in its own process, so a slow backend never holds up the readings.
send(Token, {Activity, PerMinute}) ->
    Body = io_lib:format("{\"token\":\"~s\",\"activity\":\"~s\",\"per_minute\":~b}",
                         [Token, Activity, PerMinute]),
    Request = {?URL, [], "application/json", iolist_to_binary(Body)},
    spawn(fun() ->
        case httpc:request(post, Request, [{timeout, 2000}], []) of
            {ok, {{_, Status, _}, _, _}} when Status < 300 -> ok;
            {ok, {{_, Status, _}, _, _}} ->
                io:format("Backend answered ~p~n", [Status]);
            {error, Reason} ->
                io:format("Could not reach backend: ~p~n", [Reason])
        end
    end).