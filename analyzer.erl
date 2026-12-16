-module(analyzer).
-export([calc/1]).

-define(MIN_SWING, 0.5).      % rad/s, less than this is still
-define(MIN_REGULAR, 0.45).   % 0-1, how regular the leg swing must be

%% Readings: about 5 seconds of {Time, {Ax,Ay,Az}, {Gx,Gy,Gz}}, oldest first.
%% Returns {Activity, PerMinute}: steps/min for walking, RPM for cycling.
calc(Readings) when length(Readings) < 50 ->
    {not_enough_data, 0};
calc(Readings) ->
    {Times, Accs, Gyros} = lists:unzip3(Readings),
    Swing = main_rotation(Gyros),
    case rms(Swing) < ?MIN_SWING of
        true  -> {still, 0};
        false -> moving(Times, Accs, Swing)
    end.

moving(Times, Accs, Swing) ->
    Freq = main_frequency(Swing, Times),
    case regularity(Swing, Times, Freq) < ?MIN_REGULAR of
        true ->
            {other, 0};
        false ->
            Shake = centered([magnitude(A) || A <- Accs]),
            Once = power(Shake, Times, Freq),
            More = lists:sum([power(Shake, Times, M * Freq) || M <- [2, 3, 4]]),
            case More > Once of
                true  -> {walking, round(Freq * 2 * 60)};
                false -> {cycling, round(Freq * 60)}
            end
    end.

%% Step 1: basic helpers
magnitude({X, Y, Z}) -> math:sqrt(X*X + Y*Y + Z*Z).

centered(Xs) ->
    Mean = lists:sum(Xs) / length(Xs),
    [X - Mean || X <- Xs].

rms(Xs) -> math:sqrt(dot(Xs, Xs) / length(Xs)).

dot(As, Bs) -> lists:sum(lists:zipwith(fun(A, B) -> A * B end, As, Bs)).

%% Step 2: turn 3 gyro axes into 1 number, along the axis that swings most
main_rotation(Gyros) ->
    {Xs, Ys, Zs} = lists:unzip3(Gyros),
    Cols = [centered(Xs), centered(Ys), centered(Zs)],
    Cov = [[dot(A, B) || B <- Cols] || A <- Cols],
    {_, Start} = lists:max([{lists:nth(I, lists:nth(I, Cov)), lists:nth(I, Cov)}
                            || I <- [1, 2, 3]]),
    [Vx, Vy, Vz] = find_axis(Cov, Start, 30),
    [Cx, Cy, Cz] = Cols,
    lists:zipwith3(fun(X, Y, Z) -> Vx*X + Vy*Y + Vz*Z end, Cx, Cy, Cz).

find_axis(_Cov, V, 0) -> unit(V);
find_axis(Cov, V, N) ->
    U = unit(V),
    find_axis(Cov, [dot(Row, U) || Row <- Cov], N - 1).

unit(V) ->
    case math:sqrt(dot(V, V)) of
        Len when Len > 0 -> [X / Len || X <- V];
        _ -> V
    end.

%% Step 3: try 0.5 to 2.2 swings per second and keep the strongest
main_frequency(Swing, Times) ->
    {_, Freq} = lists:max([{power(Swing, Times, F), F}
                           || I <- lists:seq(0, 34), F <- [0.5 + I * 0.05]]),
    Freq.

%% How strongly a signal repeats Freq times per second
power(Xs, Times, Freq) ->
    T0 = hd(Times),
    Length = lists:last(Times) - T0,
    {Re, Im} = lists:foldl(
        fun({X, Time}, {R, I}) ->
            T = Time - T0,
            Fade = 0.5 - 0.5 * math:cos(2 * math:pi() * T / Length),
            Angle = 2 * math:pi() * Freq * T,
            {R + X * Fade * math:cos(Angle), I + X * Fade * math:sin(Angle)}
        end, {0.0, 0.0}, lists:zip(Xs, Times)),
    Re * Re + Im * Im.

%% Step 4: compare the swing with itself one cycle later, 1 = identical
regularity(Swing, Times, Freq) ->
    N = length(Swing),
    Rate = (N - 1) / (lists:last(Times) - hd(Times)),
    Lag = max(1, round(Rate / Freq)),
    A = lists:sublist(Swing, N - Lag),
    B = lists:nthtail(Lag, Swing),
    dot(A, B) / (length(A) * rms(A) * rms(B) + 1.0e-9).